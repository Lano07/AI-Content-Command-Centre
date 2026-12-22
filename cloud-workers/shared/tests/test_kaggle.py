"""Milestone 3: image jobs on Kaggle's free GPUs, tested against a stand-in for the Kaggle CLI.

A real run needs your Kaggle account, so these tests use ``fixtures/fake_kaggle.py``,
which answers ``kaggle kernels push/status/output`` the way the real CLI does. The
remote SDXL script itself is run for real by ``test_the_remote_script_makes_images``
when ACCC_TEST_DIFFUSERS_PYTHON points at a Python with torch and diffusers.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobCancelled, RetryableJobError
from accc_worker.handlers.kaggle import TEMPLATE, build_job, scene_images
from accc_worker.kaggle import (
    MAX_PICK_UPS,
    kernel_metadata,
    last_lines,
    parse_status,
    parse_version,
    render_script,
)
from accc_worker.protocol import JobManifest
from accc_worker.tools import ToolConfig, engine_problems

REPO = Path(__file__).resolve().parents[3]
FAKE = Path(__file__).parent / "fixtures" / "fake_kaggle.py"
WORKFLOW = json.loads((REPO / "workflows" / "image" / "sdxl-scenes.v1.json").read_text("utf-8"))


def manifest(  # type: ignore[no-untyped-def]
    manifest_data, attempt: int = 1, job_id: str = "job_test", **params: Any
) -> JobManifest:
    data = manifest_data("image.sdxl-scenes", engine="diffusers", attempt=attempt)
    data["job_id"] = job_id
    data["provider_id"] = "kaggle-free"
    data["workflow"]["engine_config"] = WORKFLOW["engine_config"]
    data["parameters"] = {"scenes": ["a fox at dawn", "fresh snow"], **params}
    data["outputs"] = WORKFLOW["outputs"]
    return JobManifest.from_dict(data)


@pytest.fixture
def kaggle_ctx(manifest_data, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    state = tmp_path / "kaggle-state"
    state.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_STATE", str(state))
    monkeypatch.setenv("ACCC_KAGGLE_POLL_SECONDS", "0.01")
    tools = ToolConfig(
        kaggle_command=(sys.executable, str(FAKE)),
        kaggle_username="tester",
        state_dir=tmp_path / "notes",
    )

    def make(mode: str = "ok", **params: Any) -> JobContext:
        monkeypatch.setenv("FAKE_KAGGLE_MODE", mode)
        workdir = tmp_path / f"work-{len(list(tmp_path.glob('work-*')))}"
        workdir.mkdir()
        return JobContext(manifest=manifest(manifest_data, **params), workdir=workdir, tools=tools)

    make.state = state  # type: ignore[attr-defined]
    return make


def fake_state(kaggle_ctx) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return json.loads((kaggle_ctx.state / "state.json").read_text())  # type: ignore[no-any-return]


# -- the pieces ------------------------------------------------------------------------------


def test_the_notebook_is_private_headless_and_on_a_gpu() -> None:
    meta = kernel_metadata("tester", "accc-scene-images", "NvidiaTeslaT4")
    assert meta["id"] == "tester/accc-scene-images"
    assert (meta["is_private"], meta["enable_gpu"], meta["enable_internet"]) == (
        "true",
        "true",
        "true",
    )
    assert (meta["kernel_type"], meta["code_file"], meta["machine_shape"]) == (
        "script",
        "run.py",
        "NvidiaTeslaT4",
    )


def test_the_job_is_embedded_in_the_script_safely() -> None:
    job = {"job_id": "job_1", "attempt": 2, "prompts": ['quotes " and \\ and """ survive']}
    script = render_script(TEMPLATE.read_text(encoding="utf-8"), job)
    compile(script, "run.py", "exec")  # still valid Python
    encoded = script.split('b64decode("', 1)[1].split('"', 1)[0]
    assert json.loads(base64.b64decode(encoded)) == job
    with pytest.raises(ValueError, match="exactly once"):
        render_script("no placeholder here", job)


@pytest.mark.parametrize(
    ("printed", "status"),
    [
        ('u/k has status "KernelWorkerStatus.QUEUED"', "queued"),
        ('u/k has status "KernelWorkerStatus.NEW_SCRIPT"', "queued"),
        ('u/k has status "KernelWorkerStatus.RUNNING"', "running"),
        ('u/k has status "KernelWorkerStatus.COMPLETE"', "complete"),
        ('u/k has status "KernelWorkerStatus.ERROR"\nFailure message: "x"', "error"),
        ('u/k has status "KernelWorkerStatus.CANCEL_ACKNOWLEDGED"', "cancelled"),
        ('u/k has status "complete"', "complete"),
        ("something else", "unknown"),
    ],
)
def test_kaggle_statuses_are_read(printed: str, status: str) -> None:
    assert parse_status(printed) == status


def test_push_versions_are_read() -> None:
    assert parse_version("Kernel version 12 successfully pushed.  Please check progress at x") == 12
    assert parse_version("Kernel version successfully pushed.") is None


def test_scene_prompts_share_the_style(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    job = build_job(kaggle_ctx(style="watercolour", size="1024x1024", seed=42))
    assert job["prompts"] == ["a fox at dawn, watercolour", "fresh snow, watercolour"]
    assert (job["width"], job["height"], job["seed"]) == (1024, 1024, 42)
    assert (
        job["model_repo"] == "stabilityai/stable-diffusion-xl-base-1.0" and job["variant"] == "fp16"
    )
    unstyled = build_job(kaggle_ctx("plain", style="", seed=None))
    assert unstyled["prompts"] == ["a fox at dawn", "fresh snow"]
    assert 0 <= unstyled["seed"] < 2**32  # a random seed is chosen and recorded


def test_the_engine_needs_the_cli_and_a_username(tmp_path: Path) -> None:
    assert "tools install kaggle" in str(engine_problems(ToolConfig())["diffusers"])
    cli = ToolConfig(kaggle_command=("kaggle",))
    assert "ACCC_KAGGLE_USERNAME" in str(engine_problems(cli)["diffusers"])
    ready = ToolConfig(kaggle_command=("kaggle",), kaggle_username="tester")
    assert engine_problems(ready)["diffusers"] is None
    installed = ToolConfig(tools_dir=tmp_path)
    assert installed.kaggle_cli is None
    assert ToolConfig.from_environment({"ACCC_KAGGLE_USERNAME": "  me "}).kaggle_username == "me"


# -- a whole job against the stand-in CLI ---------------------------------------------------------


def test_a_job_runs_on_kaggle_and_returns_its_images(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("ok", seed=5)
    files = scene_images(ctx)
    assert [(f.path.name, f.role, f.media_type) for f in files] == [
        ("scene_01.png", "images", "image/png"),
        ("scene_02.png", "images", "image/png"),
    ]
    assert [f.metadata["seed"] for f in files] == [5, 6]
    assert files[0].metadata["kaggle_version"] == 7
    pushed = fake_state(kaggle_ctx)
    assert pushed["metadata"]["is_private"] == "true" and pushed["accelerator"] == "NvidiaTeslaT4"
    assert pushed["job"]["job_id"] == ctx.manifest.job_id
    assert ctx.metrics["gpu"] == "Tesla T4" and ctx.metrics["seconds_per_image"] == 14.2
    assert "kaggle: queued" in ctx.log_tail() and "kaggle: running" in ctx.log_tail()


def test_takes_and_sharpening_come_back_labelled(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("ok", seed=5, takes=2, sharpen=True, sharpen_strength=0.25)
    files = scene_images(ctx)
    pushed = fake_state(kaggle_ctx)["job"]
    assert pushed["takes"] == 2
    assert pushed["sharpen"] == {"width": 1080, "height": 1920, "strength": 0.25, "steps": 30}
    assert [f.path.name for f in files] == [
        "scene_01_take_1.png",
        "scene_01_take_2.png",
        "scene_02_take_1.png",
        "scene_02_take_2.png",
    ]
    assert [(f.metadata["scene"], f.metadata["take"]) for f in files] == [
        (1, 1),
        (1, 2),
        (2, 1),
        (2, 2),
    ]
    assert [f.metadata["seed"] for f in files] == [5, 1005, 6, 1006]
    assert files[0].metadata["width"] == 1080 and files[0].metadata["height"] == 1920
    assert ctx.metrics["takes"] == 2 and ctx.metrics["sharpen"] == "done"


def test_an_earlier_runs_output_is_never_used(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("stale")
    files = scene_images(ctx)
    assert len(files) == 2
    assert fake_state(kaggle_ctx)["outputs"] == 3  # two stale downloads were ignored


@pytest.mark.parametrize(
    ("mode", "error", "code"),
    [
        ("signed_out", FatalJobError, "kaggle_not_signed_in"),
        ("push_error", FatalJobError, "kaggle_push_refused"),
        ("remote_oom", FatalJobError, "kaggle_out_of_memory"),
        ("remote_failed", RetryableJobError, "kaggle_run_failed"),
        ("crash", RetryableJobError, "kaggle_run_failed"),
        ("nothing_left", RetryableJobError, "kaggle_run_failed"),
    ],
)
def test_failures_are_explained(kaggle_ctx, mode: str, error: type, code: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(error) as info:
        scene_images(kaggle_ctx(mode))
    assert info.value.code == code


def test_the_last_lines_of_a_runs_log() -> None:
    pieces = [{"data": "one\n"}, {"data": "\r 10%|#\r 90%|###\n\nTrace"}, {"data": "back\n"}]
    assert last_lines(json.dumps(pieces), 2) == [" 90%|###", "Traceback"]
    assert last_lines("plain text\n\nof two lines\n") == ["plain text", "of two lines"]
    assert last_lines('[{"data": "cut sho') == ['[{"data": "cut sho']
    assert last_lines("") == []


def test_a_failed_run_says_why_in_the_jobs_log(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("crash")  # stopped by Kaggle before it could report anything itself
    with pytest.raises(RetryableJobError, match="said last"):
        scene_images(ctx)
    log = ctx.log_tail()
    assert "on Kaggle: Your notebook tried to allocate more memory than is available." in log
    assert "27.9 of 30 free GPU hours" in log  # what it cost matters even more after a failure
    ctx = kaggle_ctx("remote_failed", attempt=2)
    with pytest.raises(RetryableJobError, match="ValueError: boom"):
        scene_images(ctx)
    assert 'on Kaggle:   File "run.py", line 7, in work' in ctx.log_tail()


def test_the_job_tells_how_many_free_gpu_hours_are_left(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("ok")
    scene_images(ctx)
    assert (ctx.metrics["free_gpu_hours_used"], ctx.metrics["free_gpu_hours_left"]) == (2.1, 27.9)
    assert "27.9 of 30 free GPU hours left this week (2.1 used); new hours on 2026-12-26" in (
        ctx.log_tail()
    )
    ctx = kaggle_ctx("no_quota")  # Kaggle does not say: the images count, not the hours
    assert scene_images(ctx)
    assert "free_gpu_hours_left" not in ctx.metrics and "free GPU hours" not in ctx.log_tail()


def test_cancelling_stops_waiting_for_kaggle(kaggle_ctx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ACCC_KAGGLE_POLL_SECONDS", "5")
    ctx = kaggle_ctx("ok")
    threading.Timer(0.5, lambda: ctx.cancel("cancelled by the command centre")).start()
    with pytest.raises(JobCancelled):
        scene_images(ctx)


# -- interrupted: a closed worker window, a sleeping laptop, no network ----------------------------


def interrupt(ctx: JobContext) -> None:
    """The worker loses its job while the run is working on Kaggle."""
    threading.Timer(0.5, lambda: ctx.cancel("lease lost")).start()
    with pytest.raises(JobCancelled):
        scene_images(ctx)


def test_an_interrupted_job_picks_its_run_up_again(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    interrupt(kaggle_ctx("still_running", seed=5))
    ctx = kaggle_ctx("ok", attempt=2)
    files = scene_images(ctx)
    assert [f.path.name for f in files] == ["scene_01.png", "scene_02.png"]
    assert [f.metadata["seed"] for f in files] == [5, 6]  # the first attempt's own images
    assert files[0].metadata["kaggle_version"] == 7
    assert fake_state(kaggle_ctx)["pushes"] == 1  # no second run, no GPU time lost
    assert "waiting for it instead of starting another" in ctx.log_tail()


def test_another_job_starts_its_own_run(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    interrupt(kaggle_ctx("still_running"))
    assert len(scene_images(kaggle_ctx("ok", job_id="job_other"))) == 2
    assert fake_state(kaggle_ctx)["pushes"] == 2


def test_a_failed_run_is_not_picked_up(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(RetryableJobError):
        scene_images(kaggle_ctx("remote_failed"))
    assert len(scene_images(kaggle_ctx("ok", attempt=2))) == 2
    assert fake_state(kaggle_ctx)["pushes"] == 2


def test_a_run_is_not_picked_up_for_ever(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    assert scene_images(kaggle_ctx("ok"))  # made, but (say) the upload always fails
    for attempt in range(2, 2 + MAX_PICK_UPS):
        assert scene_images(kaggle_ctx("ok", attempt=attempt))
    assert fake_state(kaggle_ctx)["pushes"] == 1
    assert scene_images(kaggle_ctx("ok", attempt=9))
    assert fake_state(kaggle_ctx)["pushes"] == 2


def test_an_hour_of_waiting_does_not_fill_the_jobs_log(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("ok")
    scene_images(ctx)
    log = ctx.log_tail()
    assert "pushed version 7" in log and "kaggle: complete" in log
    assert "kaggle status" not in log  # asked every 20 seconds; the page shows the last 50 lines


def test_a_moment_without_network_does_not_cost_the_run(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = kaggle_ctx("flaky")
    assert len(scene_images(ctx)) == 2
    state = fake_state(kaggle_ctx)
    assert state["pushes"] == 1 and state["outputs"] == 2
    assert "Failed to resolve 'www.kaggle.com' (trying again)" in ctx.log_tail()


def test_a_long_outage_leaves_the_run_for_the_next_attempt(kaggle_ctx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("accc_worker.handlers.kaggle.TROUBLE_LIMIT", 1)
    with pytest.raises(RetryableJobError) as info:
        scene_images(kaggle_ctx("flaky"))
    assert info.value.code == "kaggle_cli_failed"
    assert len(scene_images(kaggle_ctx("ok", attempt=2))) == 2
    assert fake_state(kaggle_ctx)["pushes"] == 1


def test_notes_are_a_help_not_a_condition(kaggle_ctx, tmp_path) -> None:  # type: ignore[no-untyped-def]
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "kaggle-accc-scene-images.json").write_text("not json", encoding="utf-8")
    assert len(scene_images(kaggle_ctx("ok"))) == 2
    (notes / "kaggle-accc-scene-images.json").unlink()
    notes.rmdir()
    notes.write_text("a file where the folder should be", encoding="utf-8")
    ctx = kaggle_ctx("ok", attempt=2)
    assert len(scene_images(ctx)) == 2
    assert "could not write down which run this is" in ctx.log_tail()


def test_missing_setup_is_explained(manifest_data, tmp_path) -> None:  # type: ignore[no-untyped-def]
    for tools, words in (
        (ToolConfig(), "tools install kaggle"),
        (ToolConfig(kaggle_command=("kaggle",)), "ACCC_KAGGLE_USERNAME"),
    ):
        workdir = tmp_path / words.split()[0]
        workdir.mkdir()
        ctx = JobContext(manifest=manifest(manifest_data), workdir=workdir, tools=tools)
        with pytest.raises(FatalJobError, match=words):
            scene_images(ctx)


# -- the script that runs on Kaggle, for real (optional) -------------------------------------------

DIFFUSERS_PYTHON = os.environ.get("ACCC_TEST_DIFFUSERS_PYTHON")


@pytest.mark.skipif(
    not DIFFUSERS_PYTHON,
    reason="set ACCC_TEST_DIFFUSERS_PYTHON to a Python with torch and diffusers",
)
def test_the_remote_script_makes_images(tmp_path: Path) -> None:
    job = {
        "job_id": "job_real",
        "attempt": 1,
        "model_repo": "hf-internal-testing/tiny-stable-diffusion-xl-pipe",  # a few MB, for CPUs
        "variant": None,
        "packages": [],
        "require_gpu": False,
        "use_safetensors": False,  # the tiny test model has only .bin weights
        "prompts": ["a red fox at dawn", "fresh snow"],
        "negative_prompt": "blurry",
        "width": 64,
        "height": 64,
        "steps": 2,
        "guidance": 5.0,
        "seed": 3,
    }
    script = tmp_path / "run.py"
    script.write_text(render_script(TEMPLATE.read_text(encoding="utf-8"), job), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    result = subprocess.run(
        [str(DIFFUSERS_PYTHON), str(script)],
        env={**os.environ, "ACCC_OUTPUT_DIR": str(out)},
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    report = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result.returncode == 0, report
    assert report["ok"] and report["files"] == ["scene_01.png", "scene_02.png"]
    assert report["seed"] == 3 and report["versions"]["diffusers"]
    assert (out / "scene_01.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    # Version 2: two takes per scene, sharpened at a (small, for the CPU) larger size.
    job.update(
        job_id="job_takes",
        prompts=["a red fox at dawn"],
        takes=2,
        sharpen={"width": 96, "height": 128, "strength": 0.3, "steps": 4},
    )
    script.write_text(render_script(TEMPLATE.read_text(encoding="utf-8"), job), encoding="utf-8")
    again = tmp_path / "again"
    again.mkdir()
    result = subprocess.run(
        [str(DIFFUSERS_PYTHON), str(script)],
        env={**os.environ, "ACCC_OUTPUT_DIR": str(again)},
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    report = json.loads((again / "result.json").read_text(encoding="utf-8"))
    assert result.returncode == 0, report
    assert report["sharpen"] == "done" and report["takes"] == 2
    assert [(i["file"], i["take"], i["width"], i["height"]) for i in report["images"]] == [
        ("scene_01_take_1.png", 1, 96, 128),
        ("scene_01_take_2.png", 2, 96, 128),
    ]


def test_landscape_scenes_are_sharpened_to_1920x1080(kaggle_ctx) -> None:  # type: ignore[no-untyped-def]
    job = build_job(kaggle_ctx(size="1344x768", sharpen=True))
    assert (job["width"], job["height"]) == (1344, 768)
    assert (job["sharpen"]["width"], job["sharpen"]["height"]) == (1920, 1080)
    vertical = build_job(kaggle_ctx("vertical", sharpen=True))
    assert (vertical["sharpen"]["width"], vertical["sharpen"]["height"]) == (1080, 1920)
