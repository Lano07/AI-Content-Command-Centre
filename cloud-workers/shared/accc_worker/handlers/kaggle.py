"""Scene images with SDXL on a free Kaggle GPU (engine ``diffusers``, provider ``kaggle-free``).

The heavy work happens on Kaggle, in a private notebook run (``remote/sdxl_scenes.py``).
This handler, on your computer, prepares that run, waits for it while the job's lease
stays alive, and returns the images it made. See ``accc_worker.kaggle``.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
from pathlib import Path
from typing import Any

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, RetryableJobError
from accc_worker.kaggle import Kaggle, kernel_metadata, render_script
from accc_worker.protocol import SAFE_FILENAME, ProducedFile

TEMPLATE = Path(__file__).resolve().parent.parent / "remote" / "sdxl_scenes.py"
SIZES = {"768x1344": (768, 1344), "832x1216": (832, 1216), "1024x1024": (1024, 1024)}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: How many finished polls may still show an earlier run's output before giving up.
STALE_LIMIT = 15
#: The sharpening pass redraws each image at the video's full size.
SHARPEN_SIZE = (1080, 1920)
PHONE_HINT = (
    "On Kaggle, verify your phone number (Settings) so notebooks may use a GPU and the internet"
)
FATAL_HINTS = {
    "no_gpu": PHONE_HINT,
    "no_internet": PHONE_HINT,
    "out_of_memory": "Try fewer scenes in one job or a smaller image size",
    "install_failed": "Installing diffusers failed on Kaggle; the notebook's log there shows why",
}


def build_job(ctx: JobContext) -> dict[str, Any]:
    """What the remote script needs, from the job's parameters and the workflow's settings."""
    params = ctx.params
    config = ctx.manifest.workflow.engine_config
    style = str(params.get("style", "")).strip()
    prompts = [
        f"{scene.strip()}, {style}" if style else scene.strip() for scene in params["scenes"]
    ]
    width, height = SIZES.get(str(params.get("size", "768x1344")), SIZES["768x1344"])
    seed = params.get("seed")
    return {
        "job_id": ctx.manifest.job_id,
        "attempt": ctx.manifest.attempt,
        "model_repo": config["model_repo"],
        "variant": config.get("variant"),
        "packages": list(config.get("packages", [])),
        "prompts": prompts,
        "negative_prompt": str(params.get("negative_prompt", "")),
        "width": width,
        "height": height,
        "steps": int(params.get("steps", 28)),
        "guidance": float(params.get("guidance", 6.5)),
        # A fixed seed makes the run repeatable; it is recorded with every image.
        "seed": random.randint(0, 2**32 - 1) if seed is None else int(seed),  # noqa: S311
        # Version 2: several takes per scene, and a sharpening pass at the video's full size.
        "takes": int(params.get("takes", 1)),
        "sharpen": {
            "width": SHARPEN_SIZE[0],
            "height": SHARPEN_SIZE[1],
            "strength": float(params.get("sharpen_strength", 0.3)),
            "steps": 30,
        }
        if params.get("sharpen", False)
        else None,
    }


def _read_result(folder: Path) -> dict[str, Any] | None:
    path = folder / "result.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return data if isinstance(data, dict) else None


def wait_for_result(
    ctx: JobContext, kaggle: Kaggle, job: dict[str, Any]
) -> tuple[dict[str, Any], Path]:
    """Poll Kaggle until this job's run has finished, then return its result.json and folder."""
    poll = float(os.environ.get("ACCC_KAGGLE_POLL_SECONDS", "20"))
    started = time.monotonic()
    stale, last, checked = 0, "", 0
    while True:
        ctx.sleep(poll)
        status = kaggle.status()
        if status != last:
            ctx.log(f"kaggle: {status}")
            last = status
        minutes = int((time.monotonic() - started) // 60)
        if status in {"queued", "running", "unknown"}:
            where = "waiting in Kaggle's queue" if status == "queued" else "running on Kaggle"
            ctx.progress(0.1 if status == "queued" else 0.5, f"{where} ({minutes} min)")
            continue
        if status == "cancelled":
            raise FatalJobError("the run was cancelled on Kaggle", code="kaggle_cancelled")
        checked += 1
        folder = ctx.workdir / f"output-{checked}"
        kaggle.output(folder)
        result = _read_result(folder)
        ours = result is not None and (result.get("job_id"), result.get("attempt")) == (
            job["job_id"],
            job["attempt"],
        )
        if not ours:
            if status == "error":
                raise RetryableJobError(
                    "the Kaggle run failed before reporting a result (its log on Kaggle shows why)",
                    code="kaggle_run_failed",
                )
            stale += 1  # Kaggle still shows an earlier run: wait for ours
            if stale >= STALE_LIMIT:
                raise RetryableJobError("Kaggle kept reporting an earlier run", code="kaggle_stale")
            continue
        assert result is not None
        if not result.get("ok"):
            error = result.get("error") or {}
            code = str(error.get("code", "failed"))
            message = f"the Kaggle run failed: {error.get('message', 'no details')}"
            if code in FATAL_HINTS:
                raise FatalJobError(f"{message}. {FATAL_HINTS[code]}"[:1500], code=f"kaggle_{code}")
            raise RetryableJobError(message[:1500], code="kaggle_run_failed")
        return result, folder


def scene_images(ctx: JobContext) -> list[ProducedFile]:
    tools = ctx.tools
    command, username = tools.kaggle_cli, tools.kaggle_username
    if command is None:
        raise FatalJobError(
            "Kaggle CLI not installed: run `uv run accc tools install kaggle`", code="tool_missing"
        )
    if not username:
        raise FatalJobError(
            "set ACCC_KAGGLE_USERNAME in .env to your Kaggle username", code="tool_missing"
        )
    config = ctx.manifest.workflow.engine_config
    slug = str(config.get("kernel_slug", "accc-scene-images"))
    accelerator = str(config.get("accelerator", "NvidiaTeslaT4"))
    job = build_job(ctx)
    size = f"{job['width']}x{job['height']}"
    ctx.log(f"kaggle: {len(job['prompts'])} scene(s) at {size}, seed {job['seed']}")

    folder = ctx.workdir / "kernel"
    folder.mkdir()
    (folder / "run.py").write_text(
        render_script(TEMPLATE.read_text(encoding="utf-8"), job), encoding="utf-8"
    )
    metadata = kernel_metadata(username, slug, accelerator)
    (folder / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    kaggle = Kaggle(ctx, command, username, slug)
    ctx.progress(0.02, "sending the job to Kaggle")
    timeout = int(min(ctx.manifest.limits.max_runtime_seconds, 3 * 3600))
    version = kaggle.push(folder, accelerator, timeout)
    ctx.log(f"kaggle: pushed version {version or '?'} of {kaggle.kernel} (private)")

    result, output = wait_for_result(ctx, kaggle, job)
    files: list[ProducedFile] = []
    listed = result.get("images") or [
        {"file": name, "scene": i + 1, "take": 1, "seed": int(result.get("seed", job["seed"])) + i}
        for i, name in enumerate(result.get("files", []))
    ]
    for item in listed:
        name, scene = item.get("file"), int(item.get("scene", 0))
        path = output / str(name)
        if not SAFE_FILENAME.match(str(name)) or not path.is_file():
            raise RetryableJobError(
                f"the Kaggle run listed {name!r} but it was not downloaded",
                code="kaggle_output_missing",
            )
        if path.read_bytes()[:8] != PNG_SIGNATURE:
            raise FatalJobError(f"{name} from Kaggle is not a PNG image", code="kaggle_bad_output")
        prompt = job["prompts"][scene - 1] if 0 < scene <= len(job["prompts"]) else ""
        files.append(
            ProducedFile(
                path=path,
                role="images",
                media_type="image/png",
                metadata={
                    "scene": scene,
                    "take": int(item.get("take", 1)),
                    "seed": item.get("seed"),
                    "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                    "width": int(item.get("width") or job["width"]),
                    "height": int(item.get("height") or job["height"]),
                    "kaggle_version": version,
                },
            )
        )
    if not files:
        raise RetryableJobError("the Kaggle run returned no images", code="kaggle_output_missing")
    seconds = result.get("seconds") or {}
    ctx.metrics.update(
        {
            "gpu": result.get("gpu"),
            "peak_gpu_memory_gb": result.get("peak_gpu_memory_gb"),
            "seconds_per_image": seconds.get("per_image"),
            "seconds_loading_model": seconds.get("load_model"),
            "seconds_installing": seconds.get("install"),
            "seed": result.get("seed"),
            "kaggle_version": version,
            "takes": result.get("takes", 1),
            "sharpen": result.get("sharpen", "off"),
        }
    )
    ctx.progress(1.0, f"{len(files)} image(s) from Kaggle")
    return files
