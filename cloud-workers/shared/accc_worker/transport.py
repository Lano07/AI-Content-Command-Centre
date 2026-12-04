"""The interface between the worker runner and wherever jobs come from.

M1 ships ``HttpTransport`` (local workers talk to the command centre's API).
M3 adds a folder transport (job bundles in a shared Drive folder) for notebooks.
The runner and handlers do not change between transports.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from accc_worker.protocol import InputRef, JobManifest


@dataclass(frozen=True)
class HeartbeatResult:
    lease_expires_at: str
    cancel_requested: bool


@dataclass(frozen=True)
class UploadedOutput:
    filename: str
    role: str
    media_type: str
    sha256: str
    size: int
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "role": self.role,
            "media_type": self.media_type,
            "sha256": self.sha256,
            "size": self.size,
            "metadata": self.metadata,
        }


class Transport(Protocol):
    def claim(
        self, worker_id: str, providers: list[str], engines: list[str]
    ) -> JobManifest | None: ...

    def heartbeat(
        self, job: JobManifest, phase: str, progress: float, message: str
    ) -> HeartbeatResult: ...

    def download_input(self, job: JobManifest, item: InputRef, destination: Path) -> None: ...

    def upload_output(self, job: JobManifest, output: UploadedOutput, path: Path) -> None: ...

    def complete(
        self,
        job: JobManifest,
        outputs: list[UploadedOutput],
        metrics: dict[str, Any],
        log_tail: str,
    ) -> dict[str, Any]: ...

    def fail(
        self, job: JobManifest, code: str, message: str, retryable: bool, log_tail: str
    ) -> dict[str, Any]: ...
