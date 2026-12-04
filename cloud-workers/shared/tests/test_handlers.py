from __future__ import annotations

import io
import threading
import wave
from pathlib import Path

import pytest

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobCancelled, RetryableJobError
from accc_worker.handlers import get_handler, mock, supported_engines, supported_workflows
from accc_worker.media import png_dimensions
from accc_worker.protocol import check_outputs
from accc_worker.selftest import run_selftest


def _run(manifest, tmp_path: Path):
    ctx = JobContext(manifest=manifest, workdir=tmp_path)
    files = get_handler(manifest.workflow.engine, manifest.workflow.key)(ctx)
    check_outputs(manifest, files, {f.path.name: f.path.stat().st_size for f in files})
    return ctx, files


def test_registry() -> None:
    assert supported_engines() == ["diffusers", "ffmpeg", "kokoro", "mock"]
    assert {
        "mock:mock.narration",
        "kokoro:voice.kokoro-narration",
        "ffmpeg:editing.vertical-short",
        "diffusers:image.sdxl-scenes",
    } <= set(supported_workflows())
    assert get_handler("comfyui", "anything") is None


def test_placeholder_image(make_manifest, tmp_path: Path) -> None:
    ctx, files = _run(make_manifest(), tmp_path)
    assert png_dimensions(files[0].path.read_bytes()) == (90, 160)
    assert files[0].metadata["width"] == 90
    assert ctx.snapshot()[0] == 1.0


def test_same_prompt_gives_same_image(make_manifest, tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, first = _run(make_manifest(), tmp_path / "a")
    _, second = _run(make_manifest(), tmp_path / "b")
    assert first[0].path.read_bytes() == second[0].path.read_bytes()


def test_narration_outputs(make_manifest, tmp_path: Path) -> None:
    _, files = _run(make_manifest("mock.narration"), tmp_path)
    wav, srt = files
    with wave.open(io.BytesIO(wav.path.read_bytes())) as reader:
        assert reader.getframerate() == mock.SAMPLE_RATE
        duration = reader.getnframes() / reader.getframerate()
    assert duration == pytest.approx(wav.metadata["duration_seconds"], abs=0.01)
    text = srt.path.read_text(encoding="utf-8")
    assert text.startswith("1\n00:00:00,250 --> ")
    assert "Hello there." in text and "How are you?" in text


def test_narration_rejects_empty_text(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest("mock.narration", {"text": "   ", "simulate_seconds": 0})
    with pytest.raises(FatalJobError):
        mock.narration(JobContext(manifest=manifest, workdir=tmp_path))


@pytest.mark.parametrize(
    ("mode", "attempt", "error"),
    [
        ("retryable_once", 1, RetryableJobError),
        ("retryable_always", 3, RetryableJobError),
        ("fatal", 1, FatalJobError),
    ],
)
def test_fail_modes(make_manifest, tmp_path: Path, mode: str, attempt: int, error) -> None:
    manifest = make_manifest(
        parameters={
            "prompt": "x",
            "width": 8,
            "height": 8,
            "simulate_seconds": 0,
            "fail_mode": mode,
        },
        attempt=attempt,
    )
    with pytest.raises(error):
        mock.placeholder_image(JobContext(manifest=manifest, workdir=tmp_path))


def test_retryable_once_succeeds_on_second_attempt(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={
            "prompt": "x",
            "width": 8,
            "height": 8,
            "simulate_seconds": 0,
            "fail_mode": "retryable_once",
        },
        attempt=2,
    )
    assert mock.placeholder_image(JobContext(manifest=manifest, workdir=tmp_path))


def test_cancellation_stops_work_quickly(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={"prompt": "x", "width": 8, "height": 8, "simulate_seconds": 30}
    )
    ctx = JobContext(manifest=manifest, workdir=tmp_path)
    threading.Timer(0.2, ctx.cancel, args=("stop",)).start()
    with pytest.raises(JobCancelled, match="stop"):
        mock.placeholder_image(ctx)


def test_selftest(tmp_path: Path) -> None:
    lines = run_selftest(tmp_path)
    assert lines[0].startswith("OK  mock.placeholder-image -> PNG 540x960")
    assert lines[1].startswith("OK  mock.narration -> WAV")
