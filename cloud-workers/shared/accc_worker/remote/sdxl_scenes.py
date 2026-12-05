"""Make scene images with SDXL on a Kaggle GPU. This file runs on Kaggle, not on your computer.

The command centre's worker fills in JOB below and pushes this file as a private,
headless Kaggle script (one finite batch: it runs, writes its files, and stops). It:

1. installs the pinned diffusers version, leaving Kaggle's own torch build alone;
2. downloads the public SDXL model (no account or token needed);
3. makes one image per scene and writes to /kaggle/working:
       scene_01.png, scene_02.png, ...   the images
       result.json                       job id, attempt, files, timings, GPU, or an error

It contains no secrets and opens no connections other than the package and model downloads.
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

JOB = json.loads(base64.b64decode("__ACCC_JOB__").decode("utf-8"))
OUT = Path(os.environ.get("ACCC_OUTPUT_DIR", "/kaggle/working"))


def write_result(data: dict) -> None:
    (OUT / "result.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def install() -> None:
    """Install diffusers and friends without replacing Kaggle's torch (pinned by a constraint)."""
    if not JOB.get("packages"):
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
        *JOB["packages"],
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


def main() -> int:
    started = time.time()
    base = {"job_id": JOB["job_id"], "attempt": JOB["attempt"]}
    try:
        install()
        installed = time.time()
        import diffusers
        import torch
        from diffusers import StableDiffusionXLPipeline

        cuda = torch.cuda.is_available()
        if JOB.get("require_gpu", True) and not cuda:
            raise RuntimeError("no GPU: turn on the GPU accelerator for this notebook")
        device = "cuda" if cuda else "cpu"
        # safetensors files cannot run code when loaded; only the CPU test model lacks them.
        safe = JOB.get("use_safetensors", True)
        options = {"torch_dtype": torch.float16 if cuda else torch.float32, "use_safetensors": safe}
        if cuda and JOB.get("variant"):
            options["variant"] = JOB["variant"]
        pipe = StableDiffusionXLPipeline.from_pretrained(JOB["model_repo"], **options).to(device)
        pipe.set_progress_bar_config(disable=True)
        loaded = time.time()

        seed = JOB.get("seed")
        seed = random.randint(0, 2**32 - 1) if seed is None else int(seed)  # noqa: S311 - not security
        takes = max(1, min(4, int(JOB.get("takes", 1))))
        # Sharpening: enlarge each image to the video's full size, then let SDXL redraw the
        # fine detail (image-to-image at low strength) with the same, already loaded model.
        sharpen = JOB.get("sharpen")
        refine = None
        sharpen_note = "off"
        if sharpen:
            from diffusers import StableDiffusionXLImg2ImgPipeline
            from PIL import Image

            refine = StableDiffusionXLImg2ImgPipeline.from_pipe(pipe)
            refine.set_progress_bar_config(disable=True)
            pipe.vae.enable_tiling()  # decode the large image in tiles to save GPU memory
            sharpen_note = "done"
        negative = JOB.get("negative_prompt") or None
        files, images = [], []
        prompts = JOB["prompts"]
        total = len(prompts) * takes
        for index, prompt in enumerate(prompts):
            for take in range(takes):
                take_seed = seed + index + 1000 * take
                generator = torch.Generator(device=device).manual_seed(take_seed)
                image = pipe(
                    prompt=prompt,
                    negative_prompt=negative,
                    width=int(JOB["width"]),
                    height=int(JOB["height"]),
                    num_inference_steps=int(JOB["steps"]),
                    guidance_scale=float(JOB["guidance"]),
                    generator=generator,
                ).images[0]
                if refine is not None:
                    try:
                        size = (int(sharpen["width"]), int(sharpen["height"]))
                        image = refine(
                            prompt=prompt,
                            negative_prompt=negative,
                            image=image.resize(size, Image.LANCZOS),
                            strength=float(sharpen.get("strength", 0.3)),
                            num_inference_steps=int(sharpen.get("steps", 30)),
                            guidance_scale=float(JOB["guidance"]),
                            generator=torch.Generator(device=device).manual_seed(take_seed),
                        ).images[0]
                    except torch.cuda.OutOfMemoryError:
                        # Keep the image as drawn rather than lose the whole run.
                        refine, sharpen_note = None, "skipped: out of GPU memory"
                        torch.cuda.empty_cache()
                        print(json.dumps({"sharpen": sharpen_note}), flush=True)
                name = (
                    f"scene_{index + 1:02d}.png"
                    if takes == 1
                    else f"scene_{index + 1:02d}_take_{take + 1}.png"
                )
                image.save(OUT / name)
                files.append(name)
                images.append(
                    {
                        "file": name,
                        "scene": index + 1,
                        "take": take + 1,
                        "seed": take_seed,
                        "width": image.width,
                        "height": image.height,
                    }
                )
                print(json.dumps({"done": len(files), "total": total}), flush=True)
        finished = time.time()
        write_result(
            {
                **base,
                "ok": True,
                "files": files,
                "images": images,
                "takes": takes,
                "sharpen": sharpen_note,
                "seed": seed,
                "seconds": {
                    "install": round(installed - started, 1),
                    "load_model": round(loaded - installed, 1),
                    "generate": round(finished - loaded, 1),
                    "per_image": round((finished - loaded) / max(1, len(files)), 1),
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
