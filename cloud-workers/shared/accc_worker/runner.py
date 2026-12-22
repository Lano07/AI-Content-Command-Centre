"""The worker loop: claim -> run -> upload -> report.

One job at a time. While a handler runs, a heartbeat thread keeps the lease
alive, forwards progress, and stops the job if the command centre cancels it,
the lease is lost, or the runtime limit is reached.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from accc_worker.awake import keep_awake
from accc_worker.context import JobContext
from accc_worker.errors import (
    FatalJobError,
    JobCancelled,
    JobError,
    LeaseLostError,
    ProtocolError,
    RequestRejected,
    RetryableJobError,
    TransportError,
)
from accc_worker.handlers import Handler, get_handler
from accc_worker.protocol import JobManifest, check_outputs
from accc_worker.tools import ToolConfig
from accc_worker.transport import Transport, UploadedOutput

log = logging.getLogger("accc_worker")


@dataclass(frozen=True)
class JobOutcome:
    job_id: str
    status: str  # completed | failed | cancelled | lease_lost
    detail: str = ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _Heartbeat(threading.Thread):
    def __init__(self, transport: Transport, ctx: JobContext, started: float) -> None:
        super().__init__(daemon=True, name=f"heartbeat-{ctx.manifest.job_id}")
        self.transport = transport
        self.ctx = ctx
        self.started = started
        self.phase = "running"
        self.stop_event = threading.Event()
        self.lease_lost = False

    def run(self) -> None:
        manifest = self.ctx.manifest
        interval = max(1.0, manifest.lease.heartbeat_interval_seconds)
        while not self.stop_event.wait(timeout=interval):
            if time.monotonic() - self.started > manifest.limits.max_runtime_seconds:
                self.ctx.cancel("timeout: runtime limit reached")
            progress, message = self.ctx.snapshot()
            try:
                result = self.transport.heartbeat(manifest, self.phase, progress, message)
            except LeaseLostError:
                self.lease_lost = True
                self.ctx.cancel("lease lost")
                return
            except TransportError as error:
                # Keep going; if the outage outlasts the lease, the server re-queues the job.
                log.warning("heartbeat failed for %s: %s", manifest.job_id, error)
                continue
            if result.cancel_requested:
                self.ctx.cancel("cancelled by the command centre")
                return


class Worker:
    def __init__(
        self,
        transport: Transport,
        *,
        worker_id: str,
        providers: list[str],
        engines: list[str],
        workdir_root: Path | None = None,
        keep_workdirs: bool = False,
        handler_lookup: Any = get_handler,
        tools: ToolConfig | None = None,
    ) -> None:
        if not worker_id or len(worker_id) > 64:
            raise ValueError("worker_id must be 1-64 characters")
        self.transport = transport
        self.worker_id = worker_id
        self.providers = providers
        self.engines = engines
        self.workdir_root = workdir_root
        self.keep_workdirs = keep_workdirs
        self._lookup = handler_lookup
        self.tools = tools if tools is not None else ToolConfig.from_environment()

    def run_once(self) -> JobOutcome | None:
        """Claim and process at most one job. Returns ``None`` when no job was waiting."""
        manifest = self.transport.claim(self.worker_id, self.providers, self.engines)
        if manifest is None:
            return None
        with keep_awake():
            return self.process(manifest)

    def run(
        self,
        *,
        poll_interval: float = 5.0,
        max_jobs: int | None = None,
        exit_when_idle: bool = False,
        stop_event: threading.Event | None = None,
    ) -> list[JobOutcome]:
        outcomes: list[JobOutcome] = []
        stop_event = stop_event or threading.Event()
        while not stop_event.is_set():
            try:
                outcome = self.run_once()
            except RequestRejected as error:
                if error.status in {401, 403, 422}:
                    raise  # wrong token or protocol: polling again will not fix it
                log.warning("the command centre refused a claim: %s", error)
                outcome = None
            except TransportError as error:
                log.warning("could not reach the command centre: %s", error)
                outcome = None
                if exit_when_idle:
                    raise
            if outcome is None:
                if exit_when_idle:
                    break
                stop_event.wait(timeout=poll_interval)
                continue
            outcomes.append(outcome)
            log.info("job %s finished: %s %s", outcome.job_id, outcome.status, outcome.detail)
            if max_jobs is not None and len(outcomes) >= max_jobs:
                break
        return outcomes

    # -- one job ------------------------------------------------------------
    def process(self, manifest: JobManifest) -> JobOutcome:
        job_id = manifest.job_id
        log.info("claimed %s (%s, attempt %d)", job_id, manifest.workflow.id, manifest.attempt)
        handler: Handler | None = self._lookup(manifest.workflow.engine, manifest.workflow.key)
        if handler is None:
            return self._report_failure(
                manifest,
                None,
                "unsupported_workflow",
                f"this worker cannot run {manifest.workflow.engine}:{manifest.workflow.key}",
                retryable=False,
            )

        root = Path(
            tempfile.mkdtemp(prefix=f"{job_id}-a{manifest.attempt}-", dir=self.workdir_root)
        )
        ctx = JobContext(manifest=manifest, workdir=root, tools=self.tools)
        started = time.monotonic()
        heartbeat = _Heartbeat(self.transport, ctx, started)
        try:
            try:
                self.transport.heartbeat(manifest, "running", 0.0, "started")
            except LeaseLostError:
                return JobOutcome(job_id, "lease_lost", "lease lost before start")
            heartbeat.start()
            try:
                ctx.inputs = self._download_inputs(manifest, ctx)
                files = handler(ctx)
                ctx.check_cancelled()
            except LeaseLostError:
                heartbeat.lease_lost = True
                return JobOutcome(job_id, "lease_lost", "lease lost while downloading inputs")
            except JobCancelled as cancelled:
                return self._cancelled(manifest, ctx, heartbeat, cancelled.reason)
            except JobError as error:
                return self._report_failure(
                    manifest, ctx, error.code, str(error), retryable=error.retryable
                )
            except Exception as error:  # a bug in a handler must not kill the worker
                log.exception("handler crashed for %s", job_id)
                return self._report_failure(
                    manifest,
                    ctx,
                    "handler_crashed",
                    f"{type(error).__name__}: {error}",
                    retryable=False,
                )

            sizes = {f.path.name: f.path.stat().st_size for f in files}
            try:
                check_outputs(manifest, files, sizes)
            except ProtocolError as error:
                return self._report_failure(
                    manifest, ctx, "invalid_outputs", str(error), retryable=False
                )

            heartbeat.phase = "uploading"
            uploaded: list[UploadedOutput] = []
            try:
                self.transport.heartbeat(manifest, "uploading", 1.0, "uploading outputs")
                for produced in files:
                    output = UploadedOutput(
                        filename=produced.path.name,
                        role=produced.role,
                        media_type=produced.media_type,
                        sha256=sha256_file(produced.path),
                        size=sizes[produced.path.name],
                        metadata=dict(produced.metadata),
                    )
                    ctx.check_cancelled()
                    self.transport.upload_output(manifest, output, produced.path)
                    uploaded.append(output)
                metrics = {**ctx.metrics, "runtime_seconds": round(time.monotonic() - started, 3)}
                self.transport.complete(manifest, uploaded, metrics, ctx.log_tail())
            except (LeaseLostError, JobCancelled) as stop:
                return JobOutcome(job_id, "lease_lost", f"stopped during upload: {stop}")
            except RequestRejected as rejected:
                # The command centre refused an output (failed validation): retrying won't help.
                return self._report_failure(
                    manifest, ctx, "output_rejected", str(rejected), retryable=False
                )
            except TransportError as error:
                # Network trouble: report if we can; otherwise the lease expires and it re-queues.
                return self._report_failure(
                    manifest, ctx, "upload_failed", str(error), retryable=True
                )
            return JobOutcome(job_id, "completed", f"{len(uploaded)} output(s)")
        except KeyboardInterrupt:
            self._report_failure(
                manifest, ctx, "worker_interrupted", "worker was stopped", retryable=True
            )
            raise
        finally:
            heartbeat.stop_event.set()
            if not self.keep_workdirs:
                shutil.rmtree(root, ignore_errors=True)

    def _download_inputs(self, manifest: JobManifest, ctx: JobContext) -> dict[str, list[Path]]:
        """Fetch the job's input files and check each one's size and sha256."""
        if not manifest.inputs:
            return {}
        folder = ctx.workdir / "inputs"
        folder.mkdir()
        found: dict[str, list[Path]] = {}
        for index, item in enumerate(manifest.inputs):
            ctx.check_cancelled()
            ctx.progress(0.0, f"downloading input {index + 1} of {len(manifest.inputs)}")
            # Prefixed with role and position: inputs from different jobs often share a name.
            target = folder / f"{item.role}_{index:02d}_{item.filename}"
            try:
                self.transport.download_input(manifest, item, target)
            except LeaseLostError:
                raise
            except RequestRejected as error:
                raise FatalJobError(str(error), code="input_unavailable") from None
            except TransportError as error:
                raise RetryableJobError(str(error), code="input_download_failed") from None
            size = target.stat().st_size
            if size != item.size or sha256_file(target) != item.sha256:
                raise RetryableJobError(
                    f"input {item.filename} arrived damaged (size {size}, expected {item.size})",
                    code="input_corrupted",
                )
            found.setdefault(item.role, []).append(target)
        ctx.log(f"downloaded {len(manifest.inputs)} input file(s)")
        return found

    def _cancelled(
        self, manifest: JobManifest, ctx: JobContext, heartbeat: _Heartbeat, reason: str
    ) -> JobOutcome:
        if reason.startswith("timeout"):
            return self._report_failure(manifest, ctx, "timeout", reason, retryable=False)
        # Cancelled by the server or lease lost: the server already knows; report nothing.
        status = "lease_lost" if heartbeat.lease_lost else "cancelled"
        return JobOutcome(manifest.job_id, status, reason)

    def _report_failure(
        self,
        manifest: JobManifest,
        ctx: JobContext | None,
        code: str,
        message: str,
        *,
        retryable: bool,
    ) -> JobOutcome:
        log.warning("job %s failed (%s): %s", manifest.job_id, code, message)
        try:
            self.transport.fail(manifest, code, message, retryable, ctx.log_tail() if ctx else "")
        except LeaseLostError:
            return JobOutcome(manifest.job_id, "lease_lost", message)
        except TransportError as error:
            log.warning("could not report failure for %s: %s", manifest.job_id, error)
        return JobOutcome(manifest.job_id, "failed", f"{code}: {message}")
