from __future__ import annotations

from typing import Any

import pytest

from accc_worker import PROTOCOL
from accc_worker.protocol import JobManifest

IMAGE_OUTPUTS = [{"role": "image", "media_types": ["image/png"], "min_count": 1, "max_count": 1}]
VOICE_OUTPUTS = [
    {"role": "narration", "media_types": ["audio/wav"], "min_count": 1, "max_count": 1},
    {"role": "captions", "media_types": ["application/x-subrip"], "min_count": 1, "max_count": 1},
]


def manifest_dict(
    key: str = "mock.placeholder-image",
    parameters: dict[str, Any] | None = None,
    *,
    attempt: int = 1,
    outputs: list[dict[str, Any]] | None = None,
    max_runtime_seconds: float = 60,
    max_output_bytes: int = 50 * 1024 * 1024,
    engine: str = "mock",
) -> dict[str, Any]:
    if parameters is None:
        parameters = (
            {"prompt": "a fox", "width": 90, "height": 160, "simulate_seconds": 0}
            if key == "mock.placeholder-image"
            else {"text": "Hello there. How are you?", "simulate_seconds": 0}
        )
    if outputs is None:
        outputs = IMAGE_OUTPUTS if key == "mock.placeholder-image" else VOICE_OUTPUTS
    return {
        "protocol": PROTOCOL,
        "job_id": "job_test",
        "attempt": attempt,
        "provider_id": "mock",
        "capability": "image",
        "lease": {
            "token": "lease",
            "expires_at": "2099-01-01T00:00:00Z",
            "heartbeat_interval_seconds": 1,
        },
        "workflow": {
            "id": f"{key}@1",
            "key": key,
            "version": 1,
            "engine": engine,
            "checksum": "abc",
            "engine_config": {},
        },
        "parameters": parameters,
        "inputs": [],
        "outputs": outputs,
        "limits": {
            "max_runtime_seconds": max_runtime_seconds,
            "max_output_bytes": max_output_bytes,
        },
    }


@pytest.fixture
def manifest_data():
    """Factory for raw manifest dictionaries (as the command centre sends them)."""
    return manifest_dict


@pytest.fixture
def make_manifest():
    def factory(*args: Any, **kwargs: Any) -> JobManifest:
        return JobManifest.from_dict(manifest_dict(*args, **kwargs))

    return factory
