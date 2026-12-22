"""Run an external program (FFmpeg, the Kokoro environment) as part of a job.

The program is stopped promptly when the job is cancelled, its lease is lost or its
time runs out. Its output is read on background threads, so a chatty program can
never block, and the last lines of its error output are kept for the job log.
"""

from __future__ import annotations

import subprocess
import threading
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobCancelled


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stderr_tail: str


class ToolFailed(FatalJobError):
    """An external program exited with an error."""


def _pump(stream: object, sink: Callable[[str], None]) -> None:
    for line in iter(stream.readline, ""):  # type: ignore[attr-defined]
        sink(line.rstrip("\r\n"))


def run_tool(
    ctx: JobContext,
    args: Sequence[str],
    *,
    cwd: Path,
    label: str,
    on_line: Callable[[str], None] | None = None,
    check: bool = True,
    routine: bool = False,
) -> ProcessResult:
    """Run ``args`` in ``cwd``. ``on_line`` receives each line the program prints. A
    ``routine`` command, one that is repeated many times, stays out of the job's log."""
    ctx.check_cancelled()
    if not routine:
        ctx.log(f"{label}: started")
    errors: deque[str] = deque(maxlen=40)
    process = subprocess.Popen(  # noqa: S603 - arguments are built by the handlers, never a shell
        list(args),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    readers = [
        threading.Thread(target=_pump, args=(process.stdout, on_line or (lambda _: None))),
        threading.Thread(target=_pump, args=(process.stderr, errors.append)),
    ]
    for reader in readers:
        reader.daemon = True
        reader.start()
    try:
        while process.poll() is None:
            if ctx.cancel_event.wait(timeout=0.2):
                process.kill()
                process.wait(timeout=30)
                raise JobCancelled(ctx.cancel_reason or "cancelled")
    finally:
        if process.poll() is None:  # an unexpected error in this thread: never leave it running
            process.kill()
            process.wait(timeout=30)
        for reader in readers:
            reader.join(timeout=5)
    tail = "\n".join(errors)
    if not routine:
        ctx.log(f"{label}: exit code {process.returncode}")
    if check and process.returncode != 0:
        for line in list(errors)[-8:]:
            ctx.log(f"{label}: {line}")
        last = next((line for line in reversed(errors) if line.strip()), "no error output")
        raise ToolFailed(f"{label} failed (exit code {process.returncode}): {last}"[:1500])
    return ProcessResult(process.returncode, tail)
