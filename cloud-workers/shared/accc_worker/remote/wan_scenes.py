"""Bring scene pictures to life with Wan 2.2 on a Kaggle GPU. This file runs on Kaggle, not
on your computer.

The command centre's worker fills in JOB (the settings) and FILES (the pictures) below and
pushes this file as a private, headless Kaggle script (one finite batch: it runs, writes its
files, and stops). Each picture becomes the first frame of a short clip:

1. install the pinned packages, leaving Kaggle's own torch build alone;
2. turn each scene's text ("the emus sprint through the wheat") into numbers;
3. make the movement with the two halves of Wan 2.2 I2V-A14B, in the 4-step version by
   LightX2V: the first half draws the motion, the second the detail. With two GPUs each half
   has its own, and clips pass from one to the other like on an assembly line;
4. finish each clip: enlarge it to the video's size (Real-ESRGAN), add frames in between so
   16 frames a second become 30 (RIFE), and save it as an H.264 file;
5. write to /kaggle/working:
       scene_01.mp4, scene_02.mp4, ...   the clips
       result.json                       job id, attempt, clips, timings, GPUs, or an error

Models are public (no account or token) and pinned to exact versions. The files are large,
so each one is deleted as soon as it is on the GPU. The script contains no secrets and opens
no connections other than the package and model downloads.

Licences of the networks in this file: see THIRD_PARTY.md next to it.
"""

from __future__ import annotations

import base64
import gc
import io
import json
import math
import os
import queue
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

JOB = json.loads(base64.b64decode("__ACCC_JOB__").decode("utf-8"))
#: The pictures, one after another in base85 (JOB says how many bytes each one has).
FILES = """
__ACCC_FILES__
"""
OUT = Path(os.environ.get("ACCC_OUTPUT_DIR", "/kaggle/working"))
STARTED = time.time()

#: What the model was made for: 16 frames a second, up to 81 frames (5 seconds).
MODEL_FPS = 16
SHORTEST, LONGEST = 33, 81
#: The 4-step sampler: how much noise is left before each step, and after the last one.
#: (Steps at 1, 3/4, 1/2 and 1/4, moved towards the noisy end by the model's "shift" of 5.)
SIGMAS = [5 * s / (1 + 4 * s) for s in (1.0, 0.75, 0.5, 0.25)] + [0.0]
#: Steps 1-2 belong to the high-noise half (noise above 0.9), steps 3-4 to the low-noise half.
STEPS = {"high": (0, 1), "low": (2, 3)}


class NoSpace(RuntimeError):
    pass


# -- planning (no GPU needed; tested on their own) ---------------------------------------------


def frames_out(seconds: float, fps: int) -> int:
    return max(2, round(seconds * fps))


def frames_made(seconds: float, fps: int, longest: int = LONGEST) -> int:
    """How many frames the model makes so the clip lasts ``seconds``: 4k + 1, in its range."""
    needed = (frames_out(seconds, fps) - 1) * MODEL_FPS / fps + 1
    return max(SHORTEST, min(longest, 4 * math.ceil((needed - 1) / 4) + 1))


def positions(made: int, wanted: int, fps: int) -> list[float]:
    """Where each finished frame lies between the ``made`` ones. At normal speed when the
    clip is long enough, otherwise spread out: a slightly slower movement."""
    step = min(MODEL_FPS / fps, (made - 1) / (wanted - 1))
    return [min(i * step, made - 1.0) for i in range(wanted)]


def cover(width: int, height: int, to_width: int, to_height: int) -> tuple[int, int, int, int]:
    """Enlarge to fill the frame, then crop: (width, height, left, top)."""
    scale = max(to_width / width, to_height / height)
    w, h = max(to_width, round(width * scale)), max(to_height, round(height * scale))
    return w, h, (w - to_width) // 2, (h - to_height) // 2


def pictures() -> list[bytes]:
    data = base64.b85decode("".join(FILES.split()))
    found, at = [], 0
    for size in JOB["picture_bytes"]:
        found.append(data[at : at + size])
        at += size
    if at != len(data):
        raise ValueError("the pictures in this script are damaged")
    return found


# -- the run's report ----------------------------------------------------------------------------


REPORT: dict = {
    "job_id": JOB["job_id"],
    "attempt": JOB["attempt"],
    "ok": False,
    "complete": False,
    "clips": [],
    "failed": [],
    "seconds": {},
}
LOCK = threading.Lock()


def write_result() -> None:
    """Written after every clip, so a run that is cut short still hands over what it made."""
    temporary = OUT / "result.tmp"
    temporary.write_text(json.dumps(REPORT, indent=2), encoding="utf-8")
    temporary.replace(OUT / "result.json")


def note(**values: object) -> None:
    print(json.dumps({"at": round(time.time() - STARTED), **values}), flush=True)


def failed(scene: int, reason: str) -> None:
    with LOCK:
        REPORT["failed"].append({"scene": scene, "reason": reason[:300]})
        note(scene=scene, failed=reason[:300])


def time_is_up() -> bool:
    """No more clips are started when only enough time is left to finish the ones begun."""
    left = float(JOB.get("time_budget_seconds", 10_000)) - (time.time() - STARTED)
    return left < float(JOB.get("reserve_seconds", 1200))


def classify(error: BaseException) -> str:
    text = f"{type(error).__name__}: {error}".lower()
    if isinstance(error, NoSpace) or "no space left" in text:
        return "no_space"
    if "out of memory" in text or "outofmemory" in text:
        return "out_of_memory"
    if "no gpu" in text:
        return "no_gpu"
    if any(word in text for word in ("connection", "resolve", "network", "temporary failure")):
        return "no_internet"
    if isinstance(error, subprocess.CalledProcessError):
        return "install_failed"
    return "failed"


def install() -> None:
    """Install diffusers and friends without replacing Kaggle's torch (pinned by a constraint)."""
    if not JOB.get("packages"):
        return
    import torch

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as constraints:
        constraints.write(f"torch=={torch.__version__}\n")
    command = [sys.executable, "-m", "pip", "install", "-q", *JOB["packages"], "-c"]
    subprocess.run([*command, constraints.name], check=True)  # noqa: S603 - fixed arguments


# -- models: fetched one at a time, deleted once loaded ----------------------------------------


def scratch() -> Path:
    """The roomiest place for the model files; never the folder Kaggle saves as output."""
    options = [Path(tempfile.gettempdir()), Path("/kaggle/tmp"), Path("/root")]
    usable = [p for p in options if p.is_dir() and os.access(p, os.W_OK)]
    return max(usable, key=lambda p: shutil.disk_usage(p).free) / "accc-models"


#: What was downloaded: the folder it was put in, and the path to load.
FETCHED: dict[str, tuple[Path, Path]] = {}
#: Seconds to wait before a download that broke off is tried again.
WAITS = (20, 60, 180)


def persistently(download: Callable[[], str]) -> Path:
    """Run a download. After a passing network problem it goes on where it stopped: the run
    has a lot to lose. A file that is not there, or a full disk, is reported at once."""
    for wait in WAITS:
        try:
            return Path(download())
        except Exception as error:
            code = getattr(getattr(error, "response", None), "status_code", None)
            if code in (401, 403, 404) or classify(error) == "no_space":
                raise
            note(download=f"again in {wait}s: {type(error).__name__}: {error}"[:300])
        time.sleep(wait)
    return Path(download())


def fetch(name: str) -> Path:
    """Download one part of the model (or use the test's local copy); returns its path."""
    part = JOB["models"][name]
    if "path" in part:
        return Path(part["path"])
    if name in FETCHED:
        return FETCHED[name][1]
    from huggingface_hub import hf_hub_download, snapshot_download

    folder = scratch() / name
    folder.mkdir(parents=True, exist_ok=True)
    free, needed = shutil.disk_usage(folder).free / 1e9, float(part.get("gigabytes", 1)) + 1
    if free < needed:
        raise NoSpace(f"{name} needs {needed:.0f} GB of disk space; {free:.0f} GB are free")
    started = time.time()
    where = {"repo_id": part["repo"], "revision": part["revision"], "local_dir": folder}
    if "file" in part:
        path = persistently(lambda: hf_hub_download(filename=part["file"], **where))
    else:
        path = persistently(lambda: snapshot_download(allow_patterns=part["files"], **where))
    note(downloaded=name, seconds=round(time.time() - started))
    FETCHED[name] = (folder, path)
    return path


def discard(name: str) -> None:
    if name in FETCHED:
        shutil.rmtree(FETCHED.pop(name)[0], ignore_errors=True)


def clear_memory() -> None:
    import torch

    gc.collect()
    if torch.cuda.is_available():
        for index in range(torch.cuda.device_count()):
            with torch.cuda.device(index):
                torch.cuda.empty_cache()


def read_texts(folder: Path, texts: list[str], device: object, kind: object) -> list:
    import torch
    from transformers import AutoTokenizer, UMT5EncoderModel

    tokenizer = AutoTokenizer.from_pretrained(folder / "tokenizer")
    encoder = UMT5EncoderModel.from_pretrained(folder / "text_encoder", dtype=kind).to(device)
    encoder.eval()
    # One layer per block makes numbers up to 362,000, too large for half precision, and this
    # model caps such numbers without a word. transformers keeps those layers in full
    # precision by itself; this makes sure of it.
    for name, layer in encoder.named_modules():
        if name.endswith(".wo"):
            layer.float()
    read = []
    for text in texts:
        tokens = tokenizer(
            " ".join(text.split()), max_length=512, truncation=True, return_tensors="pt"
        ).to(device)
        state = encoder(tokens.input_ids, tokens.attention_mask).last_hidden_state[0]
        padded = torch.zeros(1, 512, state.shape[1])
        padded[0, : state.shape[0]] = state.float().cpu()
        if not bool(torch.isfinite(padded).all()):
            raise ValueError("numbers overflowed in half precision")
        read.append(padded)
    return read


def encode_texts(texts: list[str], devices: list, half: object) -> list:
    """The text encoder's reading of each scene, padded with zeros to 512 words. On the GPU
    in half precision; the processor, slower but roomier, is the way out if that fails."""
    import torch

    folder = fetch("text")
    read = None
    try:
        read = read_texts(folder, texts, devices[0], half)
    except (RuntimeError, ValueError) as error:
        note(text_encoder=f"using the processor: {error}"[:300])
    clear_memory()
    if read is None:
        read = read_texts(folder, texts, "cpu", torch.bfloat16)
        clear_memory()
    discard("text")
    return read


def load_vae(device: object, kind: object) -> tuple:
    """The part that turns pictures into the model's own format and back."""
    import torch
    from diffusers import AutoencoderKLWan

    vae = AutoencoderKLWan.from_pretrained(fetch("base") / "vae", torch_dtype=kind)
    vae = vae.to(device).eval()
    shape = (1, -1, 1, 1, 1)
    mean = torch.tensor(vae.config.latents_mean, device=device).view(shape)
    std = torch.tensor(vae.config.latents_std, device=device).view(shape)
    return vae, mean, std


def through_vae(vae: object, direction: str, value: object) -> object:
    """``encode`` or ``decode``. On a GPU this starts in half precision: faster, with half the
    memory. If the memory still runs out, or a number overflows, it works once more (and from
    then on) in full precision, one tile of the picture at a time."""
    import torch

    def attempt() -> object:
        answer = getattr(vae, direction)(value.to(vae.dtype))
        return (answer.latent_dist.mode() if direction == "encode" else answer.sample).float()

    problem = "a number overflowed"
    try:
        result = attempt()
        if bool(torch.isfinite(result).all()):
            return result
    except RuntimeError as error:  # torch's "out of memory" is one of these
        problem = str(error)
    result = None  # out here, the failed attempt's memory can be given back
    note(vae=f"{direction}: in tiles from now on ({problem})"[:300])
    vae.clear_cache()
    clear_memory()
    vae.to(torch.float32)
    vae.enable_tiling()
    return attempt()


def condition(vae: tuple, picture: bytes, frames: int, device: object) -> object:
    """What the model is shown: the picture as the first frame, nothing after it, and a mask
    that says which is which."""
    import numpy as np
    import torch
    from PIL import Image

    width, height = JOB["width"], JOB["height"]
    image = Image.open(io.BytesIO(picture)).convert("RGB")
    if image.size != (width, height):
        image = image.resize((width, height), Image.LANCZOS)
    pixels = torch.from_numpy(np.asarray(image).copy()).permute(2, 0, 1).float() / 127.5 - 1
    video = torch.zeros(1, 3, frames, height, width, device=device)
    video[:, :, 0] = pixels.to(device)
    model, mean, std = vae
    latents = (through_vae(model, "encode", video) - mean) / std
    _, _, length, h, w = latents.shape
    mask = torch.zeros(1, 4, length, h, w, device=device)
    mask[:, :, 0] = 1
    return torch.cat([mask, latents], 1).cpu()


def load_half(name: str, device: object, half: object) -> object:
    """One half of Wan 2.2 (14 billion numbers, stored in 4 to 6 bits each)."""
    from diffusers import GGUFQuantizationConfig, WanTransformer3DModel

    path = fetch(name)
    if path.is_dir():  # the test's tiny model
        model = WanTransformer3DModel.from_pretrained(path, torch_dtype=half)
    else:
        model = WanTransformer3DModel.from_single_file(
            str(path),
            config=str(fetch("base")),
            subfolder="transformer",
            quantization_config=GGUFQuantizationConfig(compute_dtype=half),
            torch_dtype=half,
        )
    model = model.to(device).eval()
    discard(name)
    gc.collect()
    return model


# -- making the movement ------------------------------------------------------------------------


def two_steps(name: str, model: object, clip: dict, device: object, half: object) -> object:
    """This half's part of the work on one clip: less noise, more movement and detail."""
    import torch

    x = clip["noise"].to(device)
    shown = clip["condition"].to(device)
    text = clip["text"].to(device, half)
    for step in STEPS[name]:
        flow = model(
            hidden_states=torch.cat([x, shown], 1).to(half),
            timestep=torch.tensor([SIGMAS[step] * 1000], device=device),
            encoder_hidden_states=text,
            return_dict=False,
        )[0].float()
        x = x + (SIGMAS[step + 1] - SIGMAS[step]) * flow
    if not bool(torch.isfinite(x).all()):
        raise ValueError("the model returned numbers that are not finite")
    return x.cpu()


def shorten(clip: dict) -> bool:
    """Drop the last third of a clip that does not fit the GPU's memory (it then plays a
    little slower). The first frames do not depend on later ones, so they stay right."""
    length = clip["noise"].shape[2]
    keep = max((SHORTEST - 1) // 4 + 1, length * 2 // 3)
    if keep >= length:
        return False
    clip["noise"] = clip["noise"][:, :, :keep].clone()
    clip["condition"] = clip["condition"][:, :, :keep].clone()
    note(scene=clip["scene"], shortened_to_frames=4 * (keep - 1) + 1)
    return True


def denoise(
    name: str, model: object, device: object, half: object, inbox: queue.Queue, pass_on: Callable
) -> None:
    """Take clips from ``inbox``, do this half's two steps on each, and pass them on. A clip
    that fails is reported and left out; the others carry on."""
    import torch

    with torch.no_grad():
        while (clip := inbox.get()) is not None:
            if name == "high" and time_is_up():
                failed(clip["scene"], "no time left in this run")
                continue
            started, problem, too_big = time.time(), "", False
            try:
                clip["noise"] = two_steps(name, model, clip, device, half)
            except Exception as error:
                problem = f"{type(error).__name__}: {error}"
                too_big = classify(error) == "out_of_memory"
            if problem:  # out here, the failed attempt's memory can be given back
                clear_memory()
                if too_big and shorten(clip):
                    again: queue.Queue = queue.Queue()
                    again.put(clip)
                    again.put(None)
                    denoise(name, model, device, half, again, pass_on)
                else:
                    failed(clip["scene"], problem)
                continue
            clip[f"{name}_seconds"] = round(time.time() - started, 1)
            note(scene=clip["scene"], half=name, seconds=clip[f"{name}_seconds"])
            pass_on(clip)


def make_movement(clips: list[dict], devices: list, half: object) -> list[dict]:
    """Both halves over every clip: at the same time on two GPUs, one after the other on one."""
    made: list[dict] = []
    first, second = queue.Queue(), queue.Queue()
    for clip in clips:
        first.put(clip)
    first.put(None)
    if len(devices) > 1:
        high = load_half("high", devices[0], half)
        low = load_half("low", devices[1], half)
        note(models="loaded", gpus=len(devices))
        worker = threading.Thread(
            target=denoise, args=("low", low, devices[1], half, second, made.append)
        )
        worker.start()
        try:
            denoise("high", high, devices[0], half, first, second.put)
        finally:
            second.put(None)
            worker.join()
        del high, low
    else:
        for name, inbox, pass_on in (("high", first, second.put), ("low", second, made.append)):
            model = load_half(name, devices[0], half)
            denoise(name, model, devices[0], half, inbox, pass_on)
            del model
            clear_memory()
            second.put(None)
    clear_memory()
    return made


# -- finishing: enlarge (Real-ESRGAN) and smooth (RIFE) ----------------------------------------


def networks() -> tuple:
    """Two small public networks, written here so that nothing else has to be installed.

    Real-ESRGAN x4plus: BSD 3-Clause, (c) 2021 Xintao Wang. RIFE 4.26: MIT, (c) 2021 hzwer
    (Practical-RIFE) and (c) 2021 HolyWu (vs-rife). Full licence texts: THIRD_PARTY.md.
    """
    import torch
    from torch import nn
    from torch.nn import functional as fn

    def conv(inp: int, out: int, stride: int = 1) -> nn.Conv2d:
        return nn.Conv2d(inp, out, 3, stride, 1)

    class Dense(nn.Module):
        def __init__(self, n: int = 64, g: int = 32) -> None:
            super().__init__()
            for i in range(4):
                setattr(self, f"conv{i + 1}", conv(n + i * g, g))
            self.conv5 = conv(n + 4 * g, n)

        def forward(self, x):
            seen = [x]
            for i in range(4):
                layer = getattr(self, f"conv{i + 1}")
                seen.append(fn.leaky_relu(layer(torch.cat(seen, 1)), 0.2))
            return self.conv5(torch.cat(seen, 1)) * 0.2 + x

    class DenseBlock(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.rdb1, self.rdb2, self.rdb3 = Dense(), Dense(), Dense()

        def forward(self, x):
            return self.rdb3(self.rdb2(self.rdb1(x))) * 0.2 + x

    class Enlarger(nn.Module):
        """Real-ESRGAN x4plus: a picture four times as large, with the detail drawn in."""

        def __init__(self, blocks: int = 23, n: int = 64) -> None:
            super().__init__()
            self.conv_first = conv(3, n)
            self.body = nn.Sequential(*[DenseBlock() for _ in range(blocks)])
            self.conv_body, self.conv_up1, self.conv_up2 = conv(n, n), conv(n, n), conv(n, n)
            self.conv_hr, self.conv_last = conv(n, n), conv(n, 3)

        def forward(self, x):
            x = self.conv_first(x)
            x = x + self.conv_body(self.body(x))
            for layer in (self.conv_up1, self.conv_up2):
                x = fn.leaky_relu(layer(fn.interpolate(x, scale_factor=2, mode="nearest")), 0.2)
            return self.conv_last(fn.leaky_relu(self.conv_hr(x), 0.2))

    def warp(image, flow):
        """Move every pixel of ``image`` along ``flow``."""
        h, w = image.shape[2:]
        across = torch.linspace(-1, 1, w, device=image.device).view(1, 1, 1, w)
        down = torch.linspace(-1, 1, h, device=image.device).view(1, 1, h, 1)
        flow = flow.float()
        grid = torch.cat(
            [
                across.expand(1, 1, h, w) + flow[:, :1] * 2 / (w - 1),
                down.expand(1, 1, h, w) + flow[:, 1:2] * 2 / (h - 1),
            ],
            1,
        ).permute(0, 2, 3, 1)
        moved = fn.grid_sample(
            image.float(), grid, mode="bilinear", padding_mode="border", align_corners=True
        )
        return moved.to(image.dtype)

    class Residual(nn.Module):
        def __init__(self, c: int) -> None:
            super().__init__()
            self.conv, self.beta = conv(c, c), nn.Parameter(torch.ones(1, c, 1, 1))

        def forward(self, x):
            return fn.leaky_relu(self.conv(x) * self.beta + x, 0.2)

    class FlowBlock(nn.Module):
        def __init__(self, inp: int, c: int) -> None:
            super().__init__()
            self.conv0 = nn.Sequential(
                nn.Sequential(conv(inp, c // 2, 2), nn.LeakyReLU(0.2)),
                nn.Sequential(conv(c // 2, c, 2), nn.LeakyReLU(0.2)),
            )
            self.convblock = nn.Sequential(*[Residual(c) for _ in range(8)])
            self.lastconv = nn.Sequential(nn.ConvTranspose2d(c, 52, 4, 2, 1), nn.PixelShuffle(2))

        def forward(self, x, flow, scale):
            x = fn.interpolate(x, scale_factor=1 / scale, mode="bilinear")
            if flow is not None:
                small = fn.interpolate(flow, scale_factor=1 / scale, mode="bilinear") / scale
                x = torch.cat((x, small), 1)
            x = self.lastconv(self.convblock(self.conv0(x)))
            x = fn.interpolate(x, scale_factor=scale, mode="bilinear")
            return x[:, :4] * scale, x[:, 4:5], x[:, 5:]

    class Head(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.cnn0, self.cnn1, self.cnn2 = conv(3, 16, 2), conv(16, 16), conv(16, 16)
            self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1)

        def forward(self, x):
            for layer in (self.cnn0, self.cnn1, self.cnn2):
                x = fn.leaky_relu(layer(x), 0.2)
            return self.cnn3(x)

    class Smoother(nn.Module):
        """RIFE 4.26: the picture at moment ``t`` (0 to 1) between two frames."""

        def __init__(self) -> None:
            super().__init__()
            later = [FlowBlock(28, c) for c in (128, 96, 64, 32)]
            self.blocks = nn.ModuleList([FlowBlock(15, 192), *later])
            self.encode = Head()

        def forward(self, a, b, t):
            seen_a, seen_b = self.encode(a), self.encode(b)
            moment = torch.full_like(a[:, :1], t)
            flow, mask, extra = self.blocks[0](
                torch.cat((a, b, seen_a, seen_b, moment), 1), None, 16
            )
            for block, scale in zip(self.blocks[1:], (8, 4, 2, 1), strict=True):
                there, back = flow[:, :2], flow[:, 2:4]
                known = (
                    warp(a, there), warp(b, back), warp(seen_a, there), warp(seen_b, back),
                    moment, mask, extra,
                )  # fmt: skip
                change, mask, extra = block(torch.cat(known, 1), flow, scale)
                flow = flow + change
            share = torch.sigmoid(mask)
            return warp(a, flow[:, :2]) * share + warp(b, flow[:, 2:4]) * (1 - share)

    return Enlarger, Smoother


def load_finishers(device: object, half: object) -> tuple:
    from safetensors.torch import load_file

    def ready(network: object, name: str):
        network.load_state_dict(load_file(fetch(name)))
        return network.to(device, half).eval()

    enlarger, smoother = networks()
    return ready(enlarger(), "enlarge"), ready(smoother(), "smooth")


def open_encoder(path: Path, width: int, height: int, fps: int) -> subprocess.Popen:
    """FFmpeg, fed with raw pictures: H.264 in the HD colour formula, near-lossless."""
    import imageio_ffmpeg

    colours = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    tags = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "-", "-vf", f"{colours},{tags}",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(JOB.get("crf", 15)),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv", "-movflags", "+faststart", str(path),
    ]  # fmt: skip
    return subprocess.Popen(command, stdin=subprocess.PIPE)  # noqa: S603 - fixed arguments


def finish(clip: dict, vae: tuple, finishers: tuple, device: object, half: object) -> None:
    """Decode one clip, enlarge and smooth it, and save it as ``scene_NN.mp4``."""
    import torch
    from torch.nn import functional as fn

    started = time.time()
    model, mean, std = vae
    enlarger, smoother = finishers
    width, height, fps = JOB["out_width"], JOB["out_height"], JOB["fps"]
    with torch.no_grad():
        video = through_vae(model, "decode", clip["noise"].to(device) * std + mean)[0]
        made = video.permute(1, 0, 2, 3).add(1).div(2).clamp(0, 1).cpu()
        del video
        decoded = time.time()
        # 1. Every frame at the video's full size.
        w, h, left, top = cover(made.shape[3], made.shape[2], width, height)
        large = []
        for frame in made:
            small = frame[None].to(device, half)
            big = enlarger(small).float() if JOB.get("enlarge", True) else small.float()
            big = fn.interpolate(big, (h, w), mode="bicubic", antialias=True, align_corners=False)
            large.append(
                big[0, :, top : top + height, left : left + width].clamp(0, 1).half().cpu()
            )
        enlarged = time.time()
        # 2. The frames in between, straight into FFmpeg.
        path = OUT / f"scene_{clip['scene']:02d}.mp4"
        wanted = frames_out(clip["seconds"], fps)
        places = positions(len(large), wanted, fps)
        pad = (0, -width % 64, 0, -height % 64)
        encoder = open_encoder(path, width, height, fps)
        assert encoder.stdin is not None
        for place in places:
            before = min(int(place), len(large) - 1)
            t = place - before
            if t < 0.02 or before == len(large) - 1:
                frame = large[before].float()
            elif t > 0.98:
                frame = large[before + 1].float()
            else:
                a, b = (fn.pad(large[i][None].to(device, half), pad) for i in (before, before + 1))
                frame = smoother(a, b, t)[0, :, :height, :width].float().clamp(0, 1).cpu()
            encoder.stdin.write(frame.mul(255).round().byte().permute(1, 2, 0).numpy().tobytes())
        encoder.stdin.close()
        if encoder.wait() != 0:
            raise RuntimeError("FFmpeg could not save the clip")
    slower = (wanted - 1) / fps * MODEL_FPS / (len(large) - 1)
    entry = {
        "file": path.name,
        "scene": clip["scene"],
        "seed": clip["seed"],
        "seconds": round(wanted / fps, 3),
        "width": width,
        "height": height,
        "fps": fps,
        "frames_made": len(large),
        "slowed_by": round(max(1.0, slower), 3),
        "timing": {
            "high": clip.get("high_seconds"),
            "low": clip.get("low_seconds"),
            "decode": round(decoded - started, 1),
            "enlarge": round(enlarged - decoded, 1),
            "smooth": round(time.time() - enlarged, 1),
        },
    }
    with LOCK:
        REPORT["clips"].append(entry)
        REPORT["clips"].sort(key=lambda item: item["scene"])
        REPORT["ok"] = True
        write_result()
    note(scene=clip["scene"], saved=path.name, seconds=round(time.time() - started, 1))


def finish_all(clips: list[dict], devices: list, half: object, kind: object) -> None:
    waiting: queue.Queue = queue.Queue()
    for clip in clips:
        waiting.put(clip)
    # Loaded one after another here; the threads below only compute.
    ready = [(device, load_vae(device, kind), load_finishers(device, half)) for device in devices]

    def work(device: object, vae: tuple, finishers: tuple) -> None:
        while True:
            try:
                clip = waiting.get_nowait()
            except queue.Empty:
                return
            problem = ""
            try:
                finish(clip, vae, finishers, device, half)
            except Exception as error:  # one clip lost, the others carry on
                problem = f"{type(error).__name__}: {error}"
            if problem:
                failed(clip["scene"], problem)
                clear_memory()

    threads = [threading.Thread(target=work, args=entry) for entry in ready]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


# -- the run ------------------------------------------------------------------------------------


def prepare(devices: list, half: object, kind: object) -> list[dict]:
    """Each scene's text, picture and starting noise, ready for the model."""
    import torch

    scenes = JOB["clips"]
    texts = encode_texts([scene["text"] for scene in scenes], devices, half)
    vae = load_vae(devices[0], kind)
    channels = vae[0].config.z_dim
    seed = JOB.get("seed")
    seed = random.randint(0, 2**32 - 1) if seed is None else int(seed)  # noqa: S311 - not security
    REPORT["seed"] = seed
    clips = []
    for number, (scene, picture, text) in enumerate(zip(scenes, pictures(), texts, strict=True)):
        frames = frames_made(scene["seconds"], JOB["fps"], int(JOB.get("longest", LONGEST)))
        shown = condition(vae, picture, frames, devices[0])
        clip_seed = (seed + number) % 2**32
        generator = torch.Generator().manual_seed(clip_seed)
        noise = torch.randn((1, channels, *shown.shape[2:]), generator=generator)
        clips.append(
            {
                "scene": scene["scene"],
                "seconds": scene["seconds"],
                "seed": clip_seed,
                "text": text,
                "condition": shown,
                "noise": noise,
            }
        )
    del vae
    clear_memory()
    return clips


def run() -> None:
    import diffusers
    import torch
    import transformers

    torch.set_grad_enabled(False)
    count = torch.cuda.device_count() if torch.cuda.is_available() else 0
    if JOB.get("require_gpu", True) and not count:
        raise RuntimeError("no GPU: turn on the GPU accelerator for this notebook")
    devices = [torch.device("cuda", i) for i in range(min(2, count))] or [torch.device("cpu")]
    # The T4 has no fast bfloat16, so the GPU works in float16.
    half = getattr(torch, JOB.get("precision") or ("float16" if count else "bfloat16"))
    kind = getattr(torch, JOB.get("vae_precision") or ("float16" if count else "float32"))
    REPORT["gpu"] = f"{len(devices)}x {torch.cuda.get_device_name(0)}" if count else "cpu"
    REPORT["versions"] = {
        "torch": torch.__version__,
        "diffusers": diffusers.__version__,
        "transformers": transformers.__version__,
        "python": sys.version.split()[0],
    }
    note(gpu=REPORT["gpu"], **REPORT["versions"])

    marks = [("install", STARTED)]

    def mark(name: str) -> None:
        previous, since = marks[-1]
        REPORT["seconds"][previous] = round(time.time() - since, 1)
        marks.append((name, time.time()))

    mark("prepare")
    clips = prepare(devices, half, kind)
    mark("movement")
    made = make_movement(clips, devices, half)
    mark("finish")
    finish_all(made, devices, half, kind)
    mark("end")
    if count:
        peak = max(torch.cuda.max_memory_allocated(i) for i in range(len(devices)))
        REPORT["peak_gpu_memory_gb"] = round(peak / 1e9, 2)
    accounted = {item["scene"] for item in [*REPORT["clips"], *REPORT["failed"]]}
    for scene in JOB["clips"]:
        if scene["scene"] not in accounted:
            failed(scene["scene"], "it was lost on the way; the notebook's log shows more")
    done = len(REPORT["clips"])
    REPORT["seconds"]["per_clip"] = round((time.time() - STARTED) / max(1, done), 1)
    if not done:
        reasons = "; ".join(item["reason"] for item in REPORT["failed"]) or "no clips were made"
        raise RuntimeError(reasons)
    REPORT["complete"] = True


def main() -> int:
    try:
        # Less memory lost to fragments; must be set before torch starts using the GPU.
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        # Older download libraries keep a second copy of the files; the disk is too small for
        # that. Their "high performance" mode stays off: its buffers can take 64 GB of memory.
        os.environ.setdefault("HF_XET_CHUNK_CACHE_SIZE_BYTES", "0")
        install()
        run()
        write_result()
        return 0
    except Exception as error:  # report every failure in result.json, then fail the run
        REPORT["ok"] = bool(REPORT["clips"])
        REPORT["error"] = {
            "code": classify(error),
            "message": f"{type(error).__name__}: {error}"[:1000],
        }
        REPORT["trace"] = traceback.format_exc()[-4000:]
        write_result()
        print(traceback.format_exc(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
