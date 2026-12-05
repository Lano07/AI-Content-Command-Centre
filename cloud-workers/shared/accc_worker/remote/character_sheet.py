"""Draw a character's pose sheet with SDXL on a Kaggle GPU. This file runs on Kaggle.

The command centre's worker fills in JOB below and pushes this file as a private,
headless Kaggle script. For each take it:

1. draws the character in two to four poses side by side on a plain white background
   (one image, so every pose shows the same character);
2. optionally redraws the sheet at 1.5 times the size to sharpen it (image-to-image with
   the model already loaded);
3. cuts the poses out: the background is the colour of the image's edge, flood-filled
   from the edge, so white parts inside a figure's outline stay; the figures are then
   split where empty columns separate them, left to right;
4. writes to /kaggle/working:
       sheet_take_1.png                 the whole sheet
       pose_1_take_1.png, ...           each pose, cut out (transparent PNG)
       result.json                      job id, attempt, files, timings, GPU, or an error

The cut-out code uses the standard library only, so it is tested without a GPU. The
script contains no secrets and opens no connections other than package and model downloads.
"""

from __future__ import annotations

import base64
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

OUT = Path(os.environ.get("ACCC_OUTPUT_DIR", "/kaggle/working"))
#: Sheet sizes SDXL was trained at, by number of poses.
SIZES = {2: (1216, 832), 3: (1344, 768), 4: (1536, 640)}
TOLERANCE = 40  # how far (0-255 per channel) a pixel may be from the edge colour
MARGIN = 12  # transparent pixels kept around each cut-out


# -- cutting out (standard library only) ---------------------------------------------------


def edge_indices(width: int, height: int) -> list[int]:
    top = list(range(width))
    bottom = [(height - 1) * width + x for x in range(width)]
    sides = [y * width + x for y in range(1, height - 1) for x in (0, width - 1)]
    return top + bottom + sides


def edge_colour(rgb: bytes, width: int, height: int) -> tuple[int, int, int]:
    """The background's colour: the median of the pixels along the image's edge."""
    edge = edge_indices(width, height)
    channels = []
    for c in range(3):
        values = sorted(rgb[i * 3 + c] for i in edge)
        channels.append(values[len(values) // 2])
    return channels[0], channels[1], channels[2]


def near_mask(rgb: bytes, colour: tuple[int, int, int], tolerance: int) -> bytes:
    """1 for each pixel within ``tolerance`` of ``colour`` in every channel, else 0."""
    combined = -1
    size = len(rgb) // 3
    for c, value in enumerate(colour):
        table = bytes(1 if abs(v - value) <= tolerance else 0 for v in range(256))
        plane = rgb[c::3].translate(table)
        combined &= int.from_bytes(plane, "big")
    return combined.to_bytes(size, "big")


def background_mask(rgb: bytes, width: int, height: int, tolerance: int = TOLERANCE) -> bytearray:
    """1 for background pixels: like the edge's colour and connected to the edge."""
    size = width * height
    near = near_mask(rgb, edge_colour(rgb, width, height), tolerance)
    mask = bytearray(size)
    stack = [i for i in edge_indices(width, height) if near[i]]
    for i in stack:
        mask[i] = 1
    while stack:
        i = stack.pop()
        x = i % width
        if x > 0 and not mask[i - 1] and near[i - 1]:
            mask[i - 1] = 1
            stack.append(i - 1)
        if x < width - 1 and not mask[i + 1] and near[i + 1]:
            mask[i + 1] = 1
            stack.append(i + 1)
        if i >= width and not mask[i - width] and near[i - width]:
            mask[i - width] = 1
            stack.append(i - width)
        if i + width < size and not mask[i + width] and near[i + width]:
            mask[i + width] = 1
            stack.append(i + width)
    return mask


def column_counts(mask: bytes | bytearray, width: int, height: int) -> list[int]:
    """Foreground pixels in each column."""
    counts = [0] * width
    for y in range(height):
        row = mask[y * width : (y + 1) * width]
        for x, is_background in enumerate(row):
            if not is_background:
                counts[x] += 1
    return counts


def segments(
    counts: list[int], height: int, min_gap: int, min_width: int, speck: float = 0.004
) -> list[tuple[int, int]]:
    """Runs of occupied columns (x0, x1 exclusive), merged across gaps under ``min_gap``.

    A column counts as occupied when more than ``speck`` of its pixels are foreground, so
    stray dots do not join two figures; runs narrower than ``min_width`` are dropped.
    """
    threshold = max(1, int(height * speck))
    runs: list[list[int]] = []
    start = None
    for x, count in enumerate([*counts, 0]):
        if count > threshold and start is None:
            start = x
        elif count <= threshold and start is not None:
            if runs and start - runs[-1][1] < min_gap:
                runs[-1][1] = x
            else:
                runs.append([start, x])
            start = None
    return [(a, b) for a, b in runs if b - a >= min_width]


def bounding_box(
    mask: bytes | bytearray, width: int, height: int, x0: int, x1: int
) -> tuple[int, int, int, int] | None:
    """The smallest box (x0, y0, x1, y1 exclusive) around the foreground in columns x0..x1."""
    top, bottom, left, right = height, -1, x1, x0 - 1
    for y in range(height):
        row = mask[y * width + x0 : y * width + x1]
        if 0 in row:
            top = min(top, y)
            bottom = y
            first = row.index(0)
            last = len(row) - 1 - row[::-1].index(0)
            left = min(left, x0 + first)
            right = max(right, x0 + last)
    if bottom < 0:
        return None
    return left, top, right + 1, bottom + 1


def cut_out_plan(
    rgb: bytes, width: int, height: int, tolerance: int = TOLERANCE
) -> tuple[bytearray, list[dict]]:
    """The background mask and, left to right, each figure's box and how much it fills."""
    mask = background_mask(rgb, width, height, tolerance)
    counts = column_counts(mask, width, height)
    figures = []
    for x0, x1 in segments(counts, height, min_gap=max(4, width // 60), min_width=width // 25):
        box = bounding_box(mask, width, height, x0, x1)
        if box is None:
            continue
        left, top, right, bottom = box
        area = (right - left) * (bottom - top)
        filled = sum(counts[left:right])
        figures.append(
            {
                "box": [left, top, right, bottom],
                "coverage": round(filled / area, 3) if area else 0.0,
                "touches_edge": top == 0 or bottom == height or left == 0 or right == width,
            }
        )
    return mask, figures


# -- on Kaggle --------------------------------------------------------------------------------


def write_result(data: dict) -> None:
    (OUT / "result.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def install(job: dict) -> None:
    """Install diffusers and friends without replacing Kaggle's torch (pinned by a constraint)."""
    if not job.get("packages"):
        return
    import torch

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as constraints:
        constraints.write(f"torch=={torch.__version__}\n")
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "-q",
        *job["packages"],
        "-c",
        constraints.name,
    ]
    subprocess.run(command, check=True)  # noqa: S603 - fixed pip arguments from the job


def classify(error: BaseException) -> str:
    text = f"{type(error).__name__}: {error}".lower()
    if "out of memory" in text or "outofmemory" in text:
        return "out_of_memory"
    if "no gpu" in text:
        return "no_gpu"
    if any(word in text for word in ("connection", "resolve", "network", "temporary failure")):
        return "no_internet"
    if isinstance(error, subprocess.CalledProcessError):
        return "install_failed"
    return "failed"


def prompt_for(job: dict) -> str:
    poses = job["poses"]
    listed = "; ".join(f"{i + 1}: {pose}" for i, pose in enumerate(poses))
    return (
        f"character sheet, the same character shown {len(poses)} times side by side, "
        f"left to right: {listed}. {job['character']}. Full body, each figure separate with "
        f"empty space between them, plain pure white background, {job['style']}"
    )


def save_cut_outs(image, take: int, job: dict, seed: int, images: list, files: list) -> dict:
    from PIL import Image, ImageFilter

    rgb = image.convert("RGB")
    mask, figures = cut_out_plan(rgb.tobytes(), rgb.width, rgb.height)
    alpha = Image.frombytes("L", rgb.size, bytes(mask).translate(bytes([255, 0]) + bytes(254)))
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.7))  # soften the edge a little
    cut = rgb.convert("RGBA")
    cut.putalpha(alpha)
    poses = job["poses"]
    for index, figure in enumerate(figures, start=1):
        left, top, right, bottom = figure["box"]
        box = (
            max(0, left - MARGIN),
            max(0, top - MARGIN),
            min(rgb.width, right + MARGIN),
            min(rgb.height, bottom + MARGIN),
        )
        name = f"pose_{index}_take_{take}.png"
        piece = cut.crop(box)
        piece.save(OUT / name)
        files.append(name)
        images.append(
            {
                "file": name,
                "role": "character",
                "take": take,
                "pose": index,
                "hint": poses[index - 1] if len(figures) == len(poses) else "",
                "seed": seed,
                "width": piece.width,
                "height": piece.height,
                "coverage": figure["coverage"],
                "touches_edge": figure["touches_edge"],
            }
        )
    return {"take": take, "seed": seed, "found": len(figures), "expected": len(poses)}


def main() -> int:
    job = json.loads(base64.b64decode("__ACCC_JOB__").decode("utf-8"))
    started = time.time()
    base = {"job_id": job["job_id"], "attempt": job["attempt"]}
    try:
        install(job)
        installed = time.time()
        import diffusers
        import torch
        from diffusers import StableDiffusionXLPipeline

        cuda = torch.cuda.is_available()
        if job.get("require_gpu", True) and not cuda:
            raise RuntimeError("no GPU: turn on the GPU accelerator for this notebook")
        device = "cuda" if cuda else "cpu"
        safe = job.get("use_safetensors", True)
        options = {"torch_dtype": torch.float16 if cuda else torch.float32, "use_safetensors": safe}
        if cuda and job.get("variant"):
            options["variant"] = job["variant"]
        pipe = StableDiffusionXLPipeline.from_pretrained(job["model_repo"], **options).to(device)
        pipe.set_progress_bar_config(disable=True)
        loaded = time.time()

        seed = job.get("seed")
        seed = random.randint(0, 2**32 - 1) if seed is None else int(seed)  # noqa: S311 - not security
        width, height = int(job["width"]), int(job["height"])
        refine, sharpen_note = None, "off"
        if job.get("sharpen"):
            from diffusers import StableDiffusionXLImg2ImgPipeline

            refine = StableDiffusionXLImg2ImgPipeline.from_pipe(pipe)
            refine.set_progress_bar_config(disable=True)
            pipe.vae.enable_tiling()
            sharpen_note = "done"
        prompt, negative = prompt_for(job), job.get("negative_prompt") or None
        files: list = []
        images: list = []
        takes_report = []
        takes = max(1, min(4, int(job.get("takes", 1))))
        for take in range(1, takes + 1):
            take_seed = seed + 1000 * (take - 1)
            generator = torch.Generator(device=device).manual_seed(take_seed)
            sheet = pipe(
                prompt=prompt,
                negative_prompt=negative,
                width=width,
                height=height,
                num_inference_steps=int(job["steps"]),
                guidance_scale=float(job["guidance"]),
                generator=generator,
            ).images[0]
            if refine is not None:
                from PIL import Image

                try:
                    size = (int(width * 1.5) // 8 * 8, int(height * 1.5) // 8 * 8)
                    sheet = refine(
                        prompt=prompt,
                        negative_prompt=negative,
                        image=sheet.resize(size, Image.LANCZOS),
                        strength=0.3,
                        num_inference_steps=30,
                        guidance_scale=float(job["guidance"]),
                        generator=torch.Generator(device=device).manual_seed(take_seed),
                    ).images[0]
                except torch.cuda.OutOfMemoryError:
                    refine, sharpen_note = None, "skipped: out of GPU memory"
                    torch.cuda.empty_cache()
            name = f"sheet_take_{take}.png"
            sheet.save(OUT / name)
            files.append(name)
            images.append(
                {
                    "file": name,
                    "role": "sheet",
                    "take": take,
                    "seed": take_seed,
                    "width": sheet.width,
                    "height": sheet.height,
                }
            )
            takes_report.append(save_cut_outs(sheet, take, job, take_seed, images, files))
            print(json.dumps({"done": take, "total": takes}), flush=True)
        finished = time.time()
        write_result(
            {
                **base,
                "ok": True,
                "files": files,
                "images": images,
                "takes": takes_report,
                "sharpen": sharpen_note,
                "seed": seed,
                "seconds": {
                    "install": round(installed - started, 1),
                    "load_model": round(loaded - installed, 1),
                    "generate": round(finished - loaded, 1),
                    "per_image": round((finished - loaded) / takes, 1),
                },
                "gpu": torch.cuda.get_device_name(0) if cuda else "cpu",
                "peak_gpu_memory_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2)
                if cuda
                else 0,
                "versions": {
                    "torch": torch.__version__,
                    "diffusers": diffusers.__version__,
                    "python": sys.version.split()[0],
                },
            }
        )
        return 0
    except Exception as error:  # report every failure in result.json, then fail the run
        write_result(
            {
                **base,
                "ok": False,
                "error": {
                    "code": classify(error),
                    "message": f"{type(error).__name__}: {error}"[:1000],
                },
                "trace": traceback.format_exc()[-4000:],
            }
        )
        print(traceback.format_exc(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
