from __future__ import annotations

from pathlib import Path

import pytest

from accc_worker.errors import ProtocolError
from accc_worker.protocol import JobManifest, ProducedFile, check_outputs


def test_parses_manifest(make_manifest) -> None:
    manifest = make_manifest()
    assert manifest.workflow.key == "mock.placeholder-image"
    assert manifest.lease.heartbeat_interval_seconds == 1.0
    assert manifest.rule_for("image").media_types == ("image/png",)
    assert manifest.rule_for("nope") is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(protocol="accc.job/2"),
        lambda d: d.pop("lease"),
        lambda d: d.update(attempt="1"),
        lambda d: d["workflow"].pop("engine"),
        lambda d: d.update(outputs="image"),
    ],
)
def test_rejects_invalid_manifests(mutate, manifest_data) -> None:
    data = manifest_data()
    mutate(data)
    with pytest.raises(ProtocolError):
        JobManifest.from_dict(data)


def _file(tmp_path: Path, name: str, role: str, media_type: str, size: int = 10) -> ProducedFile:
    path = tmp_path / name
    path.write_bytes(b"x" * size)
    return ProducedFile(path=path, role=role, media_type=media_type)


def test_check_outputs_accepts_valid(tmp_path: Path, make_manifest) -> None:
    files = [_file(tmp_path, "scene.png", "image", "image/png")]
    check_outputs(make_manifest(), files, {"scene.png": 10})


@pytest.mark.parametrize(
    ("name", "role", "media_type", "message"),
    [
        ("bad name.png", "image", "image/png", "not allowed"),
        ("scene.png", "video", "image/png", "role 'video'"),
        ("scene.jpg", "image", "image/jpeg", "media type"),
    ],
)
def test_check_outputs_rejects(tmp_path: Path, make_manifest, name, role, media_type, message):
    files = [_file(tmp_path, name, role, media_type)]
    with pytest.raises(ProtocolError, match=message):
        check_outputs(make_manifest(), files, {name: 10})


def test_check_outputs_counts_and_size(tmp_path: Path, make_manifest) -> None:
    with pytest.raises(ProtocolError, match="needs 1-1"):
        check_outputs(make_manifest(), [], {})
    files = [_file(tmp_path, "scene.png", "image", "image/png", 100)]
    with pytest.raises(ProtocolError, match="limit"):
        check_outputs(make_manifest(max_output_bytes=50), files, {"scene.png": 100})
