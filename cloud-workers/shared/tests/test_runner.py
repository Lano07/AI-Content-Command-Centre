"""The worker loop against an in-memory transport: success and every failure path."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from accc_worker.context import JobContext
from accc_worker.errors import LeaseLostError, RequestRejected, TransportError
from accc_worker.protocol import JobManifest, ProducedFile
from accc_worker.runner import Worker
from accc_worker.transport import HeartbeatResult, UploadedOutput


class FakeTransport:
    def __init__(
        self,
        manifests: list[JobManifest] | None = None,
        *,
        cancel_on_heartbeat: int | None = None,
        lease_lost_on_heartbeat: int | None = None,
        upload_error: Exception | None = None,
        claim_error: Exception | None = None,
    ) -> None:
        self.queue = list(manifests or [])
        self.cancel_on = cancel_on_heartbeat
        self.lease_lost_on = lease_lost_on_heartbeat
        self.upload_error = upload_error
        self.claim_error = claim_error
        self.heartbeats: list[tuple[str, float, str]] = []
        self.uploads: list[UploadedOutput] = []
        self.completed: list[dict[str, Any]] = []
        self.failed: list[dict[str, Any]] = []

    def claim(self, worker_id: str, providers: list[str], engines: list[str]):
        if self.claim_error:
            raise self.claim_error
        return self.queue.pop(0) if self.queue else None

    def heartbeat(self, job, phase, progress, message) -> HeartbeatResult:
        self.heartbeats.append((phase, progress, message))
        count = len(self.heartbeats)
        if self.lease_lost_on is not None and count >= self.lease_lost_on:
            raise LeaseLostError("lease gone")
        cancel = self.cancel_on is not None and count >= self.cancel_on
        return HeartbeatResult("2099-01-01T00:00:00Z", cancel)

    def upload_output(self, job, output: UploadedOutput, path: Path) -> None:
        if self.upload_error:
            raise self.upload_error
        assert path.read_bytes()
        self.uploads.append(output)

    def complete(self, job, outputs, metrics, log_tail) -> dict[str, Any]:
        self.completed.append({"outputs": outputs, "metrics": metrics, "log_tail": log_tail})
        return {}

    def fail(self, job, code, message, retryable, log_tail) -> dict[str, Any]:
        self.failed.append({"code": code, "message": message, "retryable": retryable})
        return {}


def _worker(transport: FakeTransport, tmp_path: Path, **kwargs: Any) -> Worker:
    return Worker(
        transport,
        worker_id="test-worker",
        providers=["mock"],
        engines=["mock"],
        workdir_root=tmp_path,
        **kwargs,
    )


def test_successful_job(make_manifest, tmp_path: Path) -> None:
    transport = FakeTransport([make_manifest("mock.narration")])
    outcome = _worker(transport, tmp_path).run_once()
    assert outcome.status == "completed"
    assert [u.role for u in transport.uploads] == ["narration", "captions"]
    assert all(len(u.sha256) == 64 for u in transport.uploads)
    assert transport.completed[0]["metrics"]["runtime_seconds"] >= 0
    phases = [h[0] for h in transport.heartbeats]
    assert phases[0] == "running" and phases[-1] == "uploading"
    assert list(tmp_path.iterdir()) == []  # work folder cleaned up


def test_windows_stays_awake_while_a_job_runs(
    make_manifest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []

    def handler(ctx: JobContext) -> list[ProducedFile]:
        assert asked == [0x80000001]  # "keep the system running until I say otherwise"
        raise RuntimeError("even when the job goes wrong")

    transport = FakeTransport([make_manifest("mock.narration")])
    worker = _worker(transport, tmp_path, handler_lookup=lambda engine, key: handler)
    kernel32 = SimpleNamespace(SetThreadExecutionState=lambda flags: asked.append(flags.value))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel32), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert worker.run_once().status == "failed"
    assert transport.failed[0]["message"] == "RuntimeError: even when the job goes wrong"
    assert asked == [0x80000001, 0x80000000]  # and afterwards the laptop may sleep again
    assert worker.run_once() is None and len(asked) == 2  # nothing is asked while waiting


def test_no_job_waiting(tmp_path: Path) -> None:
    assert _worker(FakeTransport(), tmp_path).run_once() is None


def test_retryable_failure_is_reported(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={
            "prompt": "x",
            "width": 8,
            "height": 8,
            "simulate_seconds": 0,
            "fail_mode": "retryable_always",
        }
    )
    transport = FakeTransport([manifest])
    assert _worker(transport, tmp_path).run_once().status == "failed"
    assert transport.failed == [
        {"code": "transient_error", "retryable": True, "message": "simulated transient failure"}
    ]


def test_fatal_failure_is_reported(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={
            "prompt": "x",
            "width": 8,
            "height": 8,
            "simulate_seconds": 0,
            "fail_mode": "fatal",
        }
    )
    transport = FakeTransport([manifest])
    _worker(transport, tmp_path).run_once()
    assert transport.failed[0]["code"] == "simulated_fatal"
    assert transport.failed[0]["retryable"] is False


def test_unsupported_workflow(make_manifest, tmp_path: Path) -> None:
    transport = FakeTransport([make_manifest(engine="comfyui")])
    assert _worker(transport, tmp_path).run_once().status == "failed"
    assert transport.failed[0]["code"] == "unsupported_workflow"
    assert transport.heartbeats == []


def test_handler_crash_does_not_kill_worker(make_manifest, tmp_path: Path) -> None:
    def broken(ctx: JobContext) -> list[ProducedFile]:
        raise ZeroDivisionError("bug")

    transport = FakeTransport([make_manifest(), make_manifest()])
    worker = _worker(transport, tmp_path, handler_lookup=lambda engine, key: broken)
    outcomes = worker.run(exit_when_idle=True)
    assert [o.status for o in outcomes] == ["failed", "failed"]
    assert transport.failed[0]["code"] == "handler_crashed"


def test_invalid_outputs_are_not_uploaded(make_manifest, tmp_path: Path) -> None:
    def wrong_role(ctx: JobContext) -> list[ProducedFile]:
        path = ctx.workdir / "scene.png"
        path.write_bytes(b"\x89PNG")
        return [ProducedFile(path=path, role="thumbnail", media_type="image/png")]

    transport = FakeTransport([make_manifest()])
    _worker(transport, tmp_path, handler_lookup=lambda e, k: wrong_role).run_once()
    assert transport.failed[0]["code"] == "invalid_outputs"
    assert transport.uploads == []


def test_cancel_requested_by_server(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={"prompt": "x", "width": 8, "height": 8, "simulate_seconds": 20}
    )
    transport = FakeTransport([manifest], cancel_on_heartbeat=2)
    outcome = _worker(transport, tmp_path).run_once()
    assert outcome.status == "cancelled"
    assert transport.failed == [] and transport.completed == []


def test_lease_lost_stops_job(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={"prompt": "x", "width": 8, "height": 8, "simulate_seconds": 20}
    )
    transport = FakeTransport([manifest], lease_lost_on_heartbeat=2)
    outcome = _worker(transport, tmp_path).run_once()
    assert outcome.status == "lease_lost"
    assert transport.failed == [] and transport.completed == []


def test_runtime_limit(make_manifest, tmp_path: Path) -> None:
    manifest = make_manifest(
        parameters={"prompt": "x", "width": 8, "height": 8, "simulate_seconds": 20},
        max_runtime_seconds=0.5,
    )
    transport = FakeTransport([manifest])
    assert _worker(transport, tmp_path).run_once().status == "failed"
    assert transport.failed[0]["code"] == "timeout"
    assert transport.failed[0]["retryable"] is False


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (
            RequestRejected("HTTP 422: content does not look like image/png", 422),
            "output_rejected",
            False,
        ),
        (TransportError("connection refused"), "upload_failed", True),
    ],
)
def test_upload_problems(make_manifest, tmp_path: Path, error, code, retryable) -> None:
    transport = FakeTransport([make_manifest()], upload_error=error)
    assert _worker(transport, tmp_path).run_once().status == "failed"
    assert transport.failed[0]["code"] == code
    assert transport.failed[0]["retryable"] is retryable


def test_wrong_token_stops_the_loop(tmp_path: Path) -> None:
    transport = FakeTransport(claim_error=RequestRejected("HTTP 401: invalid token", 401))
    with pytest.raises(RequestRejected):
        _worker(transport, tmp_path).run(poll_interval=0.01)


def test_unreachable_server_keeps_polling(tmp_path: Path) -> None:
    import threading

    stop = threading.Event()
    transport = FakeTransport(claim_error=TransportError("down"))
    threading.Timer(0.1, stop.set).start()
    assert _worker(transport, tmp_path).run(poll_interval=0.01, stop_event=stop) == []


def test_worker_id_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        Worker(FakeTransport(), worker_id="", providers=["mock"], engines=["mock"])
