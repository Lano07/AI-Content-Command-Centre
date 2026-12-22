"""Images with SDXL on a free Kaggle GPU (engine ``diffusers``, provider ``kaggle-free``).

Two jobs: scene images (``remote/sdxl_scenes.py``) and character pose sheets
(``remote/character_sheet.py``, Milestone 5). The heavy work happens on Kaggle, in a
private notebook run. This handler, on your computer, prepares that run, waits for it
while the job's lease stays alive, and returns the images it made. If it is interrupted, the
job's next attempt picks the same run up again. See ``accc_worker.kaggle``. Video clips are
made the same way: ``handlers.kaggle_clips``.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobError, RetryableJobError
from accc_worker.kaggle import Kaggle, kernel_metadata, last_lines, render_script
from accc_worker.protocol import SAFE_FILENAME, ProducedFile

TEMPLATE = Path(__file__).resolve().parent.parent / "remote" / "sdxl_scenes.py"
SHEET_TEMPLATE = Path(__file__).resolve().parent.parent / "remote" / "character_sheet.py"
SIZES = {
    "768x1344": (768, 1344),
    "832x1216": (832, 1216),
    "1024x1024": (1024, 1024),
    "1344x768": (1344, 768),  # landscape (version 3), for 16:9 episodes
}
#: Pose sheet sizes SDXL was trained at, by number of poses (wide: the poses stand in a row).
SHEET_SIZES = {2: (1216, 832), 3: (1344, 768), 4: (1536, 640)}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: How many finished polls may still show an earlier run's output before giving up.
STALE_LIMIT = 15
#: How many calls in a row may fail (no network, Kaggle away) before giving up: 15 minutes or
#: more. The run goes on at Kaggle meanwhile, and the job's next attempt picks it up.
TROUBLE_LIMIT = 45
#: The same, for downloading what a failed run left behind (there may be nothing to download).
LEFTOVERS_LIMIT = 5
#: Failures that say nothing about the run itself: it may still be working, or have finished.
NOT_THE_RUN = {"kaggle_cli_failed", "kaggle_not_signed_in"}
#: The sharpening pass redraws each image at the video's full size.
SHARPEN_SIZE = (1080, 1920)
PHONE_HINT = (
    "On Kaggle, verify your phone number (Settings) so notebooks may use a GPU and the internet"
)
FATAL_HINTS = {
    "no_gpu": PHONE_HINT,
    "no_internet": PHONE_HINT,
    "out_of_memory": "Try fewer scenes in one job or a smaller size",
    "install_failed": "Installing diffusers failed on Kaggle; the notebook's log there shows why",
    "no_space": "The model files did not fit on the Kaggle machine's disk",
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
    # The sharpening pass redraws at the video's size: 1920x1080 for a landscape image.
    sharpen_width, sharpen_height = SHARPEN_SIZE if height >= width else SHARPEN_SIZE[::-1]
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
            "width": sharpen_width,
            "height": sharpen_height,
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
    ctx: JobContext, kaggle: Kaggle, job: dict[str, Any], *, try_again: bool = True
) -> tuple[dict[str, Any], Path]:
    """Poll Kaggle until this job's run has finished, then return its result.json and folder.

    A run that failed is normally repeated by itself; with ``try_again`` off (long runs that
    use much of the week's free GPU time) that is left to the operator.
    """
    failure: type[JobError] = RetryableJobError if try_again else FatalJobError
    poll = float(os.environ.get("ACCC_KAGGLE_POLL_SECONDS", "20"))
    started = time.monotonic()

    def explain(folder: Path, trace: str = "") -> None:
        """What the run said last goes into the job's log, so the job page shows why it failed."""
        for line in last_lines(trace or kaggle.log_in(folder)):
            ctx.log(f"on Kaggle: {line}")

    stale, last, checked, trouble = 0, "", 0, 0
    while True:
        ctx.sleep(poll)
        status, folder = "", ctx.workdir / f"output-{checked + 1}"
        try:
            status = kaggle.status()
            if status in {"complete", "error"}:
                checked += 1
                kaggle.output(folder)
        except RetryableJobError as error:  # the run does not notice: ask again later
            trouble += 1
            if status == "error" and trouble >= LEFTOVERS_LIMIT:
                raise failure(f"the Kaggle run failed: {error}", code="kaggle_run_failed") from None
            if trouble >= TROUBLE_LIMIT:
                raise
            if trouble == 1:
                ctx.log(f"{error} (trying again)")
            ctx.progress(0.5, "Kaggle cannot be reached; trying again")
            continue
        trouble = 0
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
        result = _read_result(folder)
        ours = result is not None and (result.get("job_id"), result.get("attempt")) == (
            job["job_id"],
            job["attempt"],
        )
        if not ours:
            if status == "error":
                explain(folder)
                raise failure(
                    "the Kaggle run failed before reporting a result; the job's log shows what it "
                    "said last",
                    code="kaggle_run_failed",
                )
            stale += 1  # Kaggle still shows an earlier run: wait for ours
            if stale >= STALE_LIMIT:
                raise RetryableJobError("Kaggle kept reporting an earlier run", code="kaggle_stale")
            continue
        assert result is not None
        if not result.get("ok"):
            explain(folder, str(result.get("trace") or ""))
            error = result.get("error") or {}
            code = str(error.get("code", "failed"))
            message = f"the Kaggle run failed: {error.get('message', 'no details')}"
            if code in FATAL_HINTS:
                raise FatalJobError(f"{message}. {FATAL_HINTS[code]}"[:1500], code=f"kaggle_{code}")
            raise failure(message[:1500], code="kaggle_run_failed")
        return result, folder


def build_sheet_job(ctx: JobContext) -> dict[str, Any]:
    """What ``remote/character_sheet.py`` needs (Milestone 5)."""
    params = ctx.params
    config = ctx.manifest.workflow.engine_config
    poses = [str(pose).strip() for pose in params["poses"]]
    width, height = SHEET_SIZES.get(len(poses), SHEET_SIZES[3])
    seed = params.get("seed")
    return {
        "job_id": ctx.manifest.job_id,
        "attempt": ctx.manifest.attempt,
        "model_repo": config["model_repo"],
        "variant": config.get("variant"),
        "packages": list(config.get("packages", [])),
        "character": str(params["character"]).strip(),
        "poses": poses,
        "style": str(params.get("style", "")).strip(),
        "negative_prompt": str(params.get("negative_prompt", "")),
        "width": width,
        "height": height,
        "steps": int(params.get("steps", 30)),
        "guidance": float(params.get("guidance", 7.0)),
        "seed": random.randint(0, 2**32 - 1) if seed is None else int(seed),  # noqa: S311
        "takes": int(params.get("takes", 2)),
        "sharpen": bool(params.get("sharpen", True)),
    }


def time_limit(ctx: JobContext) -> int:
    """How long the run may take on Kaggle, in seconds."""
    return int(min(ctx.manifest.limits.max_runtime_seconds, 3 * 3600))


def launch(
    ctx: JobContext,
    template: Path,
    job: dict[str, Any],
    default_slug: str,
    *,
    files: Sequence[bytes] = (),
    try_again: bool = True,
) -> tuple[dict[str, Any], Path, int | None]:
    """Push ``template`` with ``job`` to Kaggle and wait: (result, output folder, version).

    If an earlier attempt of this job was interrupted while its run was working on Kaggle,
    this waits for that run instead of starting a second one."""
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
    slug = str(config.get("kernel_slug", default_slug))
    kaggle = Kaggle(ctx, command, username, slug)
    if run := kaggle.pick_up():
        version, job = run.get("version"), {**job, "attempt": run["attempt"]}
        ctx.log(
            f"kaggle: this job's run is already there (version {version or '?'}, started "
            f"{run.get('started_at')}): waiting for it instead of starting another"
        )
    else:
        accelerator = str(config.get("accelerator", "NvidiaTeslaT4"))
        folder = ctx.workdir / "kernel"
        folder.mkdir()
        (folder / "run.py").write_text(
            render_script(template.read_text(encoding="utf-8"), job, files), encoding="utf-8"
        )
        metadata = json.dumps(kernel_metadata(username, slug, accelerator), indent=2)
        (folder / "kernel-metadata.json").write_text(metadata, encoding="utf-8")
        ctx.progress(0.02, "sending the job to Kaggle")
        version = kaggle.push(folder, accelerator, time_limit(ctx))
        kaggle.remember(version)
        ctx.log(f"kaggle: pushed version {version or '?'} of {kaggle.kernel} (private)")
    try:
        result, output = wait_for_result(ctx, kaggle, job, try_again=try_again)
    except JobError as error:
        if error.code not in NOT_THE_RUN:
            kaggle.forget()
            _tell_free_hours(ctx, kaggle)
        raise
    _tell_free_hours(ctx, kaggle)
    return result, output, version


def _tell_free_hours(ctx: JobContext, kaggle: Kaggle) -> None:
    """After a run, the operator sees how much of the week's free GPU time is left."""
    if hours := kaggle.gpu_hours():
        ctx.log(
            f"kaggle: {hours['left']:g} of {hours['total']:g} free GPU hours left this week "
            f"({hours['used']:g} used)"
            + (f"; new hours on {hours['renewed']}" if hours["renewed"] else "")
        )
        ctx.metrics.update(free_gpu_hours_used=hours["used"], free_gpu_hours_left=hours["left"])


def _checked_png(output: Path, name: object) -> Path:
    path = output / str(name)
    if not SAFE_FILENAME.match(str(name)) or not path.is_file():
        raise RetryableJobError(
            f"the Kaggle run listed {name!r} but it was not downloaded",
            code="kaggle_output_missing",
        )
    if path.read_bytes()[:8] != PNG_SIGNATURE:
        raise FatalJobError(f"{name} from Kaggle is not a PNG image", code="kaggle_bad_output")
    return path


def _record_metrics(ctx: JobContext, result: dict[str, Any], version: int | None) -> None:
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
            "sharpen": result.get("sharpen", "off"),
        }
    )


def character_sheets(ctx: JobContext) -> list[ProducedFile]:
    """A character's pose sheets and the poses cut out of them (Milestone 5)."""
    job = build_sheet_job(ctx)
    ctx.log(
        f"kaggle: pose sheet with {len(job['poses'])} pose(s) at {job['width']}x{job['height']}, "
        f"{job['takes']} take(s), seed {job['seed']}"
    )
    result, output, version = launch(ctx, SHEET_TEMPLATE, job, "accc-character-sheets")
    files: list[ProducedFile] = []
    for item in result.get("images") or []:
        path = _checked_png(output, item.get("file"))
        role = "sheet" if item.get("role") == "sheet" else "character"
        metadata: dict[str, Any] = {
            "take": int(item.get("take", 1)),
            "seed": item.get("seed"),
            "width": int(item.get("width") or 0),
            "height": int(item.get("height") or 0),
            "kaggle_version": version,
        }
        if role == "character":
            metadata.update(
                pose=int(item.get("pose", 0)),
                hint=str(item.get("hint", ""))[:120],
                coverage=item.get("coverage"),
                touches_edge=bool(item.get("touches_edge")),
            )
        files.append(ProducedFile(path=path, role=role, media_type="image/png", metadata=metadata))
    if not any(f.role == "sheet" for f in files):
        raise RetryableJobError(
            "the Kaggle run returned no pose sheet", code="kaggle_output_missing"
        )
    found = [t.get("found", 0) for t in result.get("takes") or []]
    for take in result.get("takes") or []:
        if take.get("found") != take.get("expected"):
            ctx.log(
                f"take {take.get('take')}: found {take.get('found')} figure(s), "
                f"asked for {take.get('expected')}; check the cut-outs"
            )
    _record_metrics(ctx, result, version)
    ctx.metrics["figures_found"] = found
    ctx.progress(1.0, f"{len(files)} image(s) from Kaggle")
    return files


def scene_images(ctx: JobContext) -> list[ProducedFile]:
    job = build_job(ctx)
    size = f"{job['width']}x{job['height']}"
    ctx.log(f"kaggle: {len(job['prompts'])} scene(s) at {size}, seed {job['seed']}")
    result, output, version = launch(ctx, TEMPLATE, job, "accc-scene-images")
    files: list[ProducedFile] = []
    listed = result.get("images") or [
        {"file": name, "scene": i + 1, "take": 1, "seed": int(result.get("seed", job["seed"])) + i}
        for i, name in enumerate(result.get("files", []))
    ]
    for item in listed:
        scene = int(item.get("scene", 0))
        path = _checked_png(output, item.get("file"))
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
    _record_metrics(ctx, result, version)
    ctx.metrics["takes"] = result.get("takes", 1)
    ctx.progress(1.0, f"{len(files)} image(s) from Kaggle")
    return files
