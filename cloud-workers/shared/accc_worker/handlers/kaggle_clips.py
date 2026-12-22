"""Short video clips made from scene pictures, with Wan 2.2 on free Kaggle GPUs (ADR-037).

The heavy work is ``remote/wan_scenes.py``, which runs on Kaggle the way the image jobs do.
A Kaggle script cannot bring files along, so this handler shrinks each picture to the size
the video model works at and packs the pictures inside the script. When the clips come back
it checks every one before handing it in.

One scene that fails does not cost the others: the job returns the clips that were made, and
a scene without a clip keeps its picture in the final video.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError
from accc_worker.handlers.ffmpeg import probe
from accc_worker.handlers.kaggle import launch, time_limit
from accc_worker.kaggle import room_for_files
from accc_worker.process import run_tool
from accc_worker.protocol import SAFE_FILENAME, ProducedFile

TEMPLATE = Path(__file__).resolve().parent.parent / "remote" / "wan_scenes.py"
#: The sizes the model works at; clips are enlarged to the video's size afterwards.
SIZES = {"480x832": (480, 832), "544x960": (544, 960)}
OUT_SIZE = (1080, 1920)
FPS = 30
#: JPEG quality for the pictures sent along (2 is best). The next one is only used when the
#: pictures do not fit in the script; eight detailed pictures fit at 2 or 3.
JPEG_QUALITIES = (2, 3, 4, 5, 7, 10, 14, 20)
#: The script stops starting clips in time to finish and save the ones it has begun.
SAFETY_SECONDS, RESERVE_SECONDS = 900, 1200


def build_job(ctx: JobContext) -> dict[str, Any]:
    """What the remote script needs, from the job's parameters and the workflow's settings."""
    params = ctx.params
    config = ctx.manifest.workflow.engine_config
    motions = [str(text).strip() for text in params["motions"]]
    seconds = [float(value) for value in params["seconds"]]
    files = ctx.inputs.get("pictures", [])
    if not files or not len(files) == len(motions) == len(seconds):
        raise FatalJobError(
            f"each picture needs one motion and one length: got {len(files)} picture(s), "
            f"{len(motions)} motion(s) and {len(seconds)} length(s)",
            code="invalid_parameters",
        )
    width, height = SIZES[str(params.get("size", "480x832"))]
    seed = params.get("seed")
    return {
        "job_id": ctx.manifest.job_id,
        "attempt": ctx.manifest.attempt,
        "models": config["models"],
        "packages": list(config.get("packages", [])),
        "clips": [
            {"scene": number, "text": text, "seconds": length}
            for number, (text, length) in enumerate(zip(motions, seconds, strict=True), start=1)
        ],
        "width": width,
        "height": height,
        "out_width": OUT_SIZE[0],
        "out_height": OUT_SIZE[1],
        "fps": FPS,
        # A fixed seed makes the run repeatable; it is recorded with every clip.
        "seed": random.randint(0, 2**32 - 1) if seed is None else int(seed),  # noqa: S311
        "time_budget_seconds": time_limit(ctx) - SAFETY_SECONDS,
        "reserve_seconds": RESERVE_SECONDS,
    }


def pack_pictures(
    ctx: JobContext, ffmpeg: str, files: list[Path], size: tuple[int, int], room: int
) -> list[bytes]:
    """The pictures as JPEGs at the model's size (cropped to fill it), together at most
    ``room`` bytes: at the best quality that fits."""
    width, height = size
    fill = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height}"
    )
    packed: list[bytes] = []
    for quality in JPEG_QUALITIES:
        packed = []
        for number, path in enumerate(files, start=1):
            target = ctx.workdir / f"picture-{number:02d}.jpg"
            args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                    "-frames:v", "1", "-vf", fill, "-pix_fmt", "yuvj444p",
                    "-q:v", str(quality), str(target)]  # fmt: skip
            run_tool(ctx, args, cwd=ctx.workdir, label=f"picture {number}")
            packed.append(target.read_bytes())
        total = sum(len(data) for data in packed)
        if total <= room:
            ctx.log(f"{len(packed)} picture(s) packed: {total // 1000} KB at quality {quality}")
            return packed
    raise FatalJobError(
        "these pictures are too detailed to send together; ask for fewer scenes in one job",
        code="pictures_too_large",
    )


def _checked_clip(ctx: JobContext, ffprobe: str, output: Path, item: dict[str, Any]) -> Path:
    name = str(item.get("file"))
    path = output / name
    if not SAFE_FILENAME.match(name) or not path.is_file():
        raise FatalJobError(
            f"the Kaggle run listed {name!r} but it was not downloaded",
            code="kaggle_output_missing",
        )
    with path.open("rb") as handle:
        if handle.read(12)[4:8] != b"ftyp":
            raise FatalJobError(f"{name} from Kaggle is not an MP4 file", code="kaggle_bad_output")
    facts = probe(ctx, ffprobe, path, "-select_streams", "v:0", "-show_entries",
                  "format=duration:stream=codec_name,width,height")  # fmt: skip
    stream = (facts.get("streams") or [{}])[0]
    seconds = float(facts.get("format", {}).get("duration") or 0)
    if stream.get("codec_name") != "h264" or seconds <= 0:
        raise FatalJobError(f"{name} from Kaggle is not a playable clip", code="kaggle_bad_output")
    item.update(seconds=seconds, width=stream.get("width"), height=stream.get("height"))
    return path


def scene_clips(ctx: JobContext) -> list[ProducedFile]:
    """One clip per picture: what the picture shows, moving as its motion text says."""
    tools = ctx.tools
    if not tools.ffmpeg or not tools.ffprobe:
        raise FatalJobError(
            "FFmpeg not found (Windows: winget install Gyan.FFmpeg)", code="tool_missing"
        )
    job = build_job(ctx)
    files = ctx.inputs["pictures"]
    room = room_for_files(
        TEMPLATE.read_text(encoding="utf-8"), {**job, "picture_bytes": [10**6] * len(files)}
    )
    ctx.progress(0.01, "packing the pictures")
    packed = pack_pictures(ctx, tools.ffmpeg, files, (job["width"], job["height"]), room)
    job["picture_bytes"] = [len(data) for data in packed]
    lengths = ", ".join(f"{clip['seconds']:.1f}s" for clip in job["clips"])
    ctx.log(
        f"kaggle: {len(packed)} clip(s) at {job['width']}x{job['height']}, seed {job['seed']}, "
        f"lengths {lengths}"
    )
    # A failed run is not repeated by itself: it may have used an hour of the week's GPU time.
    result, output, version = launch(
        ctx, TEMPLATE, job, "accc-scene-clips", files=packed, try_again=False
    )

    made: list[ProducedFile] = []
    for item in result.get("clips") or []:
        scene = int(item.get("scene", 0))
        if not 0 < scene <= len(job["clips"]):
            raise FatalJobError(
                f"Kaggle returned a clip for scene {scene}", code="kaggle_bad_output"
            )
        path = _checked_clip(ctx, tools.ffprobe, output, item)
        made.append(
            ProducedFile(
                path=path,
                role="clips",
                media_type="video/mp4",
                metadata={
                    "scene": scene,
                    "action": job["clips"][scene - 1]["text"],
                    "duration_seconds": round(item["seconds"], 3),
                    "seed": item.get("seed"),
                    "width": item["width"],
                    "height": item["height"],
                    "fps": item.get("fps"),
                    "frames_made": item.get("frames_made"),
                    "slowed_by": item.get("slowed_by"),
                    "kaggle_version": version,
                },
            )
        )
    if not made:
        raise FatalJobError("the Kaggle run returned no clips", code="kaggle_output_missing")
    _record(ctx, job, result, version, made)
    ctx.progress(1.0, f"{len(made)} clip(s) from Kaggle")
    return made


def _record(
    ctx: JobContext,
    job: dict[str, Any],
    result: dict[str, Any],
    version: int | None,
    made: list[ProducedFile],
) -> None:
    """What the operator sees at review: time used, and scenes that got no clip."""
    seconds = result.get("seconds") or {}
    reasons = {int(item.get("scene", 0)): item.get("reason") for item in result.get("failed") or []}
    done = {file.metadata["scene"] for file in made}
    missing = [clip["scene"] for clip in job["clips"] if clip["scene"] not in done]
    for scene in missing:
        ctx.log(f"no clip for picture {scene}: {reasons.get(scene) or 'the run ended before it'}")
    for item in result.get("clips") or []:
        ctx.log(f"picture {item.get('scene')}: {json.dumps(item.get('timing') or {})}")
    if error := result.get("error"):
        ctx.log(f"the run stopped early: {error.get('message')}")
    ctx.metrics.update(
        {
            "gpu": result.get("gpu"),
            "peak_gpu_memory_gb": result.get("peak_gpu_memory_gb"),
            "clips": len(made),
            "without_clip": missing,
            "minutes_on_kaggle": round(sum(seconds.get(k) or 0 for k in _PARTS) / 60, 1),
            "seconds_per_clip": seconds.get("per_clip"),
            "seconds_installing": seconds.get("install"),
            "seconds_preparing": seconds.get("prepare"),
            "seconds_moving": seconds.get("movement"),
            "seconds_finishing": seconds.get("finish"),
            "seed": result.get("seed", job["seed"]),
            "kaggle_version": version,
        }
    )


_PARTS = ("install", "prepare", "movement", "finish")
