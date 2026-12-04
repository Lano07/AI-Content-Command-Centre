"""Run the mock handlers locally with a fake manifest - a quick environment check."""

from __future__ import annotations

from pathlib import Path

from accc_worker import PROTOCOL
from accc_worker.context import JobContext
from accc_worker.handlers import mock
from accc_worker.media import png_dimensions
from accc_worker.protocol import JobManifest, check_outputs


def _manifest(key: str, parameters: dict, outputs: list[dict]) -> JobManifest:
    return JobManifest.from_dict(
        {
            "protocol": PROTOCOL,
            "job_id": f"selftest-{key}",
            "attempt": 1,
            "provider_id": "mock",
            "capability": "test",
            "lease": {"token": "selftest", "expires_at": "", "heartbeat_interval_seconds": 30},
            "workflow": {
                "id": f"{key}@1",
                "key": key,
                "version": 1,
                "engine": "mock",
                "checksum": "sha256:selftest",
            },
            "parameters": parameters,
            "inputs": [],
            "outputs": outputs,
            "limits": {"max_runtime_seconds": 60, "max_output_bytes": 50 * 1024 * 1024},
        }
    )


def run_selftest(workdir: Path) -> list[str]:
    lines: list[str] = []

    image_manifest = _manifest(
        "mock.placeholder-image",
        {"prompt": "selftest", "width": 540, "height": 960, "simulate_seconds": 0},
        [{"role": "image", "media_types": ["image/png"]}],
    )
    image_dir = workdir / "image"
    image_dir.mkdir()
    files = mock.placeholder_image(JobContext(manifest=image_manifest, workdir=image_dir))
    check_outputs(image_manifest, files, {f.path.name: f.path.stat().st_size for f in files})
    width, height = png_dimensions(files[0].path.read_bytes())
    lines.append(f"OK  mock.placeholder-image -> PNG {width}x{height}")

    voice_manifest = _manifest(
        "mock.narration",
        {"text": "This is a self test of the mock narration.", "simulate_seconds": 0},
        [
            {"role": "narration", "media_types": ["audio/wav"]},
            {"role": "captions", "media_types": ["application/x-subrip"]},
        ],
    )
    voice_dir = workdir / "voice"
    voice_dir.mkdir()
    files = mock.narration(JobContext(manifest=voice_manifest, workdir=voice_dir))
    check_outputs(voice_manifest, files, {f.path.name: f.path.stat().st_size for f in files})
    duration = files[0].metadata["duration_seconds"]
    lines.append(
        f"OK  mock.narration -> WAV {duration:.2f}s + SRT ({files[1].metadata['cues']} cues)"
    )
    return lines
