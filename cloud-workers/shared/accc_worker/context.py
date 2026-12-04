"""What a handler sees while it runs a job."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from accc_worker.errors import JobCancelled
from accc_worker.protocol import JobManifest
from accc_worker.tools import ToolConfig


@dataclass
class JobContext:
    """Runtime context passed to a handler.

    Handlers should call ``progress()`` now and then and use ``sleep()`` /
    ``check_cancelled()`` so a cancelled or timed-out job stops promptly.
    """

    manifest: JobManifest
    workdir: Path
    tools: ToolConfig = field(default_factory=ToolConfig)
    #: Downloaded input files by role, in the order the job lists them.
    inputs: dict[str, list[Path]] = field(default_factory=dict)
    #: Extra measurements to report with the result (shown to the operator at review).
    metrics: dict[str, Any] = field(default_factory=dict)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    cancel_reason: str = ""
    _progress: float = 0.0
    _message: str = ""
    _logs: deque[str] = field(default_factory=lambda: deque(maxlen=200))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def params(self) -> dict[str, Any]:
        return self.manifest.parameters

    def progress(self, fraction: float, message: str = "") -> None:
        with self._lock:
            self._progress = min(1.0, max(0.0, float(fraction)))
            if message:
                self._message = message[:200]

    def snapshot(self) -> tuple[float, str]:
        with self._lock:
            return self._progress, self._message

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"{stamp} {message}"[:500])

    def log_tail(self, limit: int = 50) -> str:
        with self._lock:
            return "\n".join(list(self._logs)[-limit:])

    def cancel(self, reason: str) -> None:
        if not self.cancel_event.is_set():
            self.cancel_reason = reason
            self.cancel_event.set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise JobCancelled(self.cancel_reason or "cancelled")

    def sleep(self, seconds: float) -> None:
        """Sleep, but wake up immediately if the job is cancelled."""
        if self.cancel_event.wait(timeout=max(0.0, seconds)):
            raise JobCancelled(self.cancel_reason or "cancelled")
