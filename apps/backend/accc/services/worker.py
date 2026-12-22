"""Worker protocol ``accc.job/1``: claim, heartbeat, upload, complete, fail, lease expiry.

A *lease* is the proof that a job belongs to one worker for a short time. The
worker renews it with heartbeats; if the worker disappears, the lease expires
and the job goes back to the queue (or fails after the last attempt). Only a
hash of the lease token is stored, and every call is checked against it, so a
stale worker can never overwrite the result of a newer attempt.

Rejected requests (bad lease, invalid upload) never change the job: the worker
is told why and reports the failure itself, or its lease simply expires.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Asset, Job, Provider, WorkerRecord, Workflow
from accc.domain import actors
from accc.domain.actors import SYSTEM
from accc.domain.enums import ApprovalAction, JobStatus
from accc.domain.files import MEDIA_TYPES, content_problem, filename_problem, media_type_problem
from accc.domain.job_states import LEASED
from accc.ids import new_id
from accc.schemas.worker import (
    ClaimRequest,
    CompleteRequest,
    FailRequest,
    HeartbeatRequest,
    HeartbeatResponse,
    JobManifestOut,
    UploadResponse,
    WorkerAck,
)
from accc.services import audit, storage
from accc.services.approvals import create_approval
from accc.services.errors import Invalid, LeaseConflict, NotFound, PayloadTooLarge
from accc.services.jobs import transition
from accc.services.policy import helper_model_ids, job_decision
from accc.services.runtime import Runtime

PROTOCOL = "accc.job/1"
WORKER_ONLINE_SECONDS = 90


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# -- workers seen --------------------------------------------------------------------


def touch_worker(
    session: Session,
    worker_id: str,
    now: datetime,
    *,
    providers: list[str] | None = None,
    engines: list[str] | None = None,
    protocol: str | None = None,
    current_job_id: str | object | None = ...,
) -> None:
    record = session.get(WorkerRecord, worker_id)
    if record is None:
        record = WorkerRecord(id=worker_id, first_seen_at=now)
        session.add(record)
    record.last_seen_at = now
    if providers is not None:
        record.providers = providers
    if engines is not None:
        record.engines = engines
    if protocol is not None:
        record.protocol = protocol
    if current_job_id is not ...:
        record.current_job_id = current_job_id  # type: ignore[assignment]


def list_workers(session: Session) -> list[tuple[WorkerRecord, bool]]:
    cutoff = timeutil.utcnow() - timedelta(seconds=WORKER_ONLINE_SECONDS)
    records = session.scalars(select(WorkerRecord).order_by(WorkerRecord.last_seen_at.desc()))
    return [(r, r.last_seen_at >= cutoff) for r in records]


def _release_worker(session: Session, job: Job) -> None:
    if job.worker_id:
        record = session.get(WorkerRecord, job.worker_id)
        if record is not None and record.current_job_id == job.id:
            record.current_job_id = None


# -- lease expiry ----------------------------------------------------------------------


def reap_expired_leases(session: Session, runtime: Runtime, now: datetime | None = None) -> int:
    """Re-queue (or fail) jobs whose worker stopped renewing its lease."""
    now = now or timeutil.utcnow()
    expired = list(
        session.scalars(select(Job).where(Job.status.in_(list(LEASED)), Job.lease_expires_at < now))
    )
    for job in expired:
        _release_worker(session, job)
        job.lease_token_hash = None
        job.lease_expires_at = None
        if job.attempt < job.max_attempts:
            transition(
                session,
                job,
                JobStatus.QUEUED,
                SYSTEM,
                f"lease expired: worker '{job.worker_id}' stopped responding; re-queued",
                {"attempt": job.attempt},
            )
        else:
            job.error_code = "lease_expired"
            job.error_message = "the worker stopped responding during the last allowed attempt"
            job.finished_at = now
            transition(
                session, job, JobStatus.FAILED, SYSTEM, job.error_message, {"attempt": job.attempt}
            )
        storage.remove_staging(runtime.settings, job.id)
    return len(expired)


def sweep_staging(session: Session, runtime: Runtime) -> int:
    """Remove upload folders of jobs that are no longer running (crash leftovers)."""
    root = runtime.settings.staging_path
    if not root.is_dir():
        return 0
    removed = 0
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        job = session.get(Job, folder.name)
        if job is None or job.status not in LEASED:
            storage.remove_staging(runtime.settings, folder.name)
            removed += 1
    return removed


# -- claim -------------------------------------------------------------------------------


def _manifest_inputs(session: Session, job: Job) -> list[dict[str, Any]]:
    inputs = []
    for item in job.inputs or []:
        asset = session.get(Asset, item["asset_id"])
        if asset is None:  # assets are never deleted; this would be a broken database
            raise NotFound(f"input file '{item['asset_id']}' of job '{job.id}' is missing")
        inputs.append(
            {
                "role": item["role"],
                "asset_id": asset.id,
                "filename": asset.filename,
                "media_type": asset.media_type,
                "size": asset.size_bytes,
                "sha256": asset.sha256,
            }
        )
    return inputs


def _manifest(session: Session, runtime: Runtime, job: Job, token: str) -> JobManifestOut:
    workflow: Workflow = job.workflow
    return JobManifestOut.model_validate(
        {
            "protocol": PROTOCOL,
            "job_id": job.id,
            "attempt": job.attempt,
            "provider_id": job.provider_id,
            "capability": job.capability,
            "lease": {
                "token": token,
                "expires_at": timeutil.isoformat(job.lease_expires_at),
                "heartbeat_interval_seconds": runtime.settings.heartbeat_interval_seconds,
            },
            "workflow": {
                "id": workflow.id,
                "key": workflow.key,
                "version": workflow.version,
                "engine": workflow.engine,
                "checksum": workflow.checksum,
                "engine_config": workflow.engine_config,
            },
            "parameters": job.parameters,
            "inputs": _manifest_inputs(session, job),
            "outputs": workflow.outputs,
            "limits": workflow.limits,
        }
    )


def claim(session: Session, runtime: Runtime, request: ClaimRequest) -> JobManifestOut | None:
    if request.protocol != PROTOCOL:
        raise Invalid(
            f"protocol '{request.protocol}' is not supported (server speaks {PROTOCOL})",
            code="unsupported_protocol",
        )
    now = timeutil.utcnow()
    reap_expired_leases(session, runtime, now)
    touch_worker(
        session,
        request.worker_id,
        now,
        providers=request.providers,
        engines=request.engines,
        protocol=request.protocol,
    )
    candidates = session.scalars(
        select(Job)
        .join(Workflow, Job.workflow_id == Workflow.id)
        .join(Provider, Job.provider_id == Provider.id)
        .where(
            Job.status == JobStatus.QUEUED,
            Job.provider_id.in_(request.providers),
            Workflow.engine.in_(request.engines),
            Provider.enabled.is_(True),
        )
        .order_by(Job.priority.desc(), Job.created_at, Job.id)
        .limit(25)
    ).all()
    worker = actors.worker(request.worker_id)
    for job in candidates:
        decision = job_decision(runtime, job)
        if not decision.allowed:
            reasons = [r.to_dict() for r in decision.reasons]
            job.policy_reasons = reasons
            provider_only = all(r.code.startswith("provider_") for r in decision.reasons)
            if provider_only:
                transition(
                    session,
                    job,
                    JobStatus.WAITING_FOR_PROVIDER,
                    SYSTEM,
                    "provider cannot be used right now",
                    {"reasons": reasons},
                )
            else:
                job.finished_at = now
                transition(
                    session,
                    job,
                    JobStatus.BLOCKED_BY_POLICY,
                    SYSTEM,
                    "refused by policy when claimed",
                    {"reasons": reasons},
                )
            continue
        token = secrets.token_urlsafe(32)
        job.attempt += 1
        job.worker_id = request.worker_id
        job.lease_token_hash = hash_token(token)
        job.lease_expires_at = now + timedelta(seconds=runtime.settings.lease_seconds)
        job.claimed_at = now
        job.heartbeat_at = now
        job.started_at = None
        job.progress = 0.0
        job.progress_message = ""
        job.cancel_requested = False
        job.error_code = None
        job.error_message = None
        transition(
            session,
            job,
            JobStatus.CLAIMED,
            worker,
            f"claimed by {request.worker_id} (attempt {job.attempt}/{job.max_attempts})",
            {"attempt": job.attempt},
        )
        touch_worker(session, request.worker_id, now, current_job_id=job.id)
        return _manifest(session, runtime, job, token)
    return None


# -- lease checks --------------------------------------------------------------------------


def _job_for_lease(session: Session, job_id: str, lease_token: str | None) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFound(f"job '{job_id}' not found")
    if (
        not lease_token
        or job.lease_token_hash is None
        or not hmac.compare_digest(job.lease_token_hash, hash_token(lease_token))
    ):
        raise LeaseConflict(
            "this lease is not valid for the job (it may have expired and been re-queued)"
        )
    return job


def _require_live_lease(job: Job, now: datetime) -> None:
    if job.status not in LEASED:
        raise LeaseConflict(f"job is {job.status}; the lease is no longer active")
    if job.lease_expires_at is None or job.lease_expires_at < now:
        raise LeaseConflict("the lease has expired")


def _advance_to(session: Session, job: Job, target: JobStatus, worker: actors.Actor) -> None:
    """Walk claimed -> running -> uploading_result as needed, recording each step."""
    order = [JobStatus.CLAIMED, JobStatus.RUNNING, JobStatus.UPLOADING_RESULT]
    while order.index(JobStatus(job.status)) < order.index(target):
        nxt = order[order.index(JobStatus(job.status)) + 1]
        if nxt == JobStatus.RUNNING:
            job.started_at = timeutil.utcnow()
        transition(
            session,
            job,
            nxt,
            worker,
            "running" if nxt == JobStatus.RUNNING else "uploading results",
        )


# -- input files ----------------------------------------------------------------------------


@dataclass(frozen=True)
class InputFile:
    path: Path
    media_type: str
    sha256: str


def input_file(
    session: Session, runtime: Runtime, job_id: str, lease_token: str | None, asset_id: str
) -> InputFile:
    """An input file of a leased job, for its worker to download."""
    job = _job_for_lease(session, job_id, lease_token)
    _require_live_lease(job, timeutil.utcnow())
    if not any(item["asset_id"] == asset_id for item in job.inputs or []):
        raise NotFound(f"file '{asset_id}' is not an input of job '{job_id}'")
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFound(f"file '{asset_id}' not found")
    path = storage.resolve_media(runtime.settings, asset.stored_path)
    if not path.is_file():
        raise NotFound(f"file '{asset_id}' is missing from the media folder")
    return InputFile(path=path, media_type=asset.media_type, sha256=asset.sha256)


# -- heartbeat ------------------------------------------------------------------------------


def heartbeat(
    session: Session,
    runtime: Runtime,
    job_id: str,
    lease_token: str | None,
    request: HeartbeatRequest,
) -> HeartbeatResponse:
    job = _job_for_lease(session, job_id, lease_token)
    now = timeutil.utcnow()
    if job.status == JobStatus.CANCELLED and job.cancel_requested:
        return HeartbeatResponse(
            lease_expires_at=timeutil.isoformat(now) or "", cancel_requested=True
        )
    _require_live_lease(job, now)
    worker = actors.worker(job.worker_id)
    target = JobStatus.RUNNING if request.phase == "running" else JobStatus.UPLOADING_RESULT
    _advance_to(session, job, target, worker)
    job.progress = request.progress
    if request.message:
        job.progress_message = request.message[:200]
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=runtime.settings.lease_seconds)
    if job.worker_id:
        touch_worker(session, job.worker_id, now, current_job_id=job.id)
    return HeartbeatResponse(
        lease_expires_at=timeutil.isoformat(job.lease_expires_at) or "",
        cancel_requested=job.cancel_requested,
    )


# -- upload ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class UploadTarget:
    path: Path
    max_bytes: int


def prepare_upload(
    session: Session,
    runtime: Runtime,
    job_id: str,
    lease_token: str | None,
    filename: str,
    role: str | None,
    media_type: str | None,
) -> UploadTarget:
    """Check an upload is allowed before reading its body."""
    job = _job_for_lease(session, job_id, lease_token)
    _require_live_lease(job, timeutil.utcnow())
    problem = filename_problem(filename)
    if problem:
        raise Invalid(problem, code="invalid_filename")
    media_type = (media_type or "").split(";")[0].strip().lower()
    rule = next((r for r in job.workflow.outputs if r["role"] == role), None)
    if rule is None:
        raise Invalid(
            f"output role '{role}' is not allowed by workflow '{job.workflow_id}'",
            code="invalid_role",
        )
    if media_type not in rule["media_types"]:
        raise Invalid(
            f"media type '{media_type}' is not allowed for role '{role}'", code="invalid_media_type"
        )
    problem = media_type_problem(filename, media_type)
    if problem:
        raise Invalid(problem, code="invalid_media_type")
    limit = min(runtime.settings.max_upload_bytes, int(job.workflow.limits["max_output_bytes"]))
    info = MEDIA_TYPES[media_type]
    if info.max_bytes is not None:
        limit = min(limit, info.max_bytes)
    folder = storage.staging_dir(runtime.settings, job.id, job.attempt)
    folder.mkdir(parents=True, exist_ok=True)
    return UploadTarget(path=folder / filename, max_bytes=limit)


async def receive_upload(
    target: UploadTarget,
    chunks: AsyncIterator[bytes],
    expected_sha256: str | None,
    media_type: str,
) -> UploadResponse:
    """Stream the body to a temporary file, verify size, checksum and content, then publish."""
    expected = (expected_sha256 or "").strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise Invalid(
            "X-ACCC-SHA256 header with the file's sha256 is required", code="missing_checksum"
        )
    temp = target.path.with_name(f".{target.path.name}.{secrets.token_hex(4)}.part")
    digest = hashlib.sha256()
    size = 0
    try:
        with temp.open("wb") as handle:
            async for chunk in chunks:
                size += len(chunk)
                if size > target.max_bytes:
                    raise PayloadTooLarge(f"upload exceeds the limit of {target.max_bytes} bytes")
                digest.update(chunk)
                handle.write(chunk)
        if digest.hexdigest() != expected:
            raise Invalid(
                "checksum mismatch: the file was corrupted or changed in transit",
                code="checksum_mismatch",
            )
        media_type = media_type.split(";")[0].strip().lower()
        problem = content_problem(temp, media_type, size)
        if problem:
            raise Invalid(problem, code="invalid_content")
        temp.replace(target.path)
    finally:
        temp.unlink(missing_ok=True)
    return UploadResponse(filename=target.path.name, size=size, sha256=expected)


# -- complete -----------------------------------------------------------------------------------


def _review_entry(asset: Asset) -> dict[str, Any]:
    """A result file as the operator's review card lists it."""
    entry: dict[str, Any] = {
        "id": asset.id,
        "role": asset.role,
        "media_type": asset.media_type,
        "filename": asset.filename,
        "size_bytes": asset.size_bytes,
    }
    action = asset.meta.get("action")
    if isinstance(action, str) and action:
        entry["caption"] = action[:800]  # what a clip was asked to show, to compare with it
    return entry


def complete(
    session: Session,
    runtime: Runtime,
    job_id: str,
    lease_token: str | None,
    request: CompleteRequest,
) -> WorkerAck:
    job = _job_for_lease(session, job_id, lease_token)
    if job.status == JobStatus.COMPLETED:
        # The same worker retried a completion that already succeeded: answer the same way.
        asset_ids = list(session.scalars(select(Asset.id).where(Asset.job_id == job.id)))
        return WorkerAck(job_id=job.id, status=job.status, duplicate=True, assets=asset_ids)
    now = timeutil.utcnow()
    _require_live_lease(job, now)
    settings = runtime.settings
    workflow = job.workflow
    rules = {r["role"]: r for r in workflow.outputs}
    staging = storage.staging_dir(settings, job.id, job.attempt)

    counts: dict[str, int] = {}
    names: set[str] = set()
    total = 0
    for output in request.outputs:
        problem = filename_problem(output.filename)
        if problem:
            raise Invalid(f"{output.filename}: {problem}", code="invalid_filename")
        if output.filename in names:
            raise Invalid(f"{output.filename} is listed twice", code="duplicate_output")
        names.add(output.filename)
        rule = rules.get(output.role)
        if rule is None:
            raise Invalid(f"output role '{output.role}' is not allowed", code="invalid_role")
        if output.media_type not in rule["media_types"]:
            raise Invalid(
                f"{output.filename}: media type not allowed for role '{output.role}'",
                code="invalid_media_type",
            )
        problem = media_type_problem(output.filename, output.media_type)
        if problem:
            raise Invalid(problem, code="invalid_media_type")
        path = staging / output.filename
        if not path.is_file():
            raise Invalid(f"{output.filename} was not uploaded", code="missing_output")
        size = path.stat().st_size
        if size != output.size:
            raise Invalid(
                f"{output.filename}: size {size} does not match {output.size}", code="size_mismatch"
            )
        if storage.sha256_file(path) != output.sha256:
            raise Invalid(f"{output.filename}: checksum does not match", code="checksum_mismatch")
        problem = content_problem(path, output.media_type, size)
        if problem:
            raise Invalid(f"{output.filename}: {problem}", code="invalid_content")
        counts[output.role] = counts.get(output.role, 0) + 1
        total += size
    for role, rule in rules.items():
        count = counts.get(role, 0)
        if not rule["min_count"] <= count <= rule["max_count"]:
            raise Invalid(
                f"role '{role}' needs {rule['min_count']}-{rule['max_count']} file(s), got {count}",
                code="output_count",
            )
    if total > int(workflow.limits["max_output_bytes"]):
        raise Invalid("outputs exceed the workflow's size limit", code="output_too_large")

    worker = actors.worker(job.worker_id)
    destination = storage.media_dir(settings, job.project_id, job.id, job.attempt)
    destination.mkdir(parents=True, exist_ok=True)
    media_root = settings.media_path.resolve()
    assets: list[Asset] = []
    provenance: dict[str, Any] = {
        "job_id": job.id,
        "attempt": job.attempt,
        "workflow_id": workflow.id,
        "workflow_checksum": workflow.checksum,
        "provider_id": job.provider_id,
        "model_id": workflow.model_id,
        "worker_id": job.worker_id,
    }
    if helpers := helper_model_ids(workflow.engine_config):
        provenance["helper_models"] = helpers
    for output in request.outputs:
        target = destination / output.filename
        (staging / output.filename).replace(target)
        asset = Asset(
            id=new_id("ast"),
            project_id=job.project_id,
            job_id=job.id,
            kind=MEDIA_TYPES[output.media_type].kind,
            role=output.role,
            filename=output.filename,
            stored_path=target.resolve().relative_to(media_root).as_posix(),
            media_type=output.media_type,
            size_bytes=output.size,
            sha256=output.sha256,
            meta={**output.metadata, "provenance": provenance},
        )
        session.add(asset)
        assets.append(asset)

    _advance_to(session, job, JobStatus.UPLOADING_RESULT, worker)
    job.metrics = request.metrics
    job.log_tail = request.log_tail[-50_000:]
    job.progress = 1.0
    job.progress_message = "completed"
    job.finished_at = now
    job.lease_expires_at = None  # the hash stays, so a retried completion is recognised
    transition(
        session,
        job,
        JobStatus.COMPLETED,
        worker,
        f"{len(assets)} output(s) imported",
        {"assets": [a.id for a in assets]},
    )
    _release_worker(session, job)
    approval = create_approval(
        session,
        action=ApprovalAction.ACCEPT_RESULT,
        subject_type="job",
        subject_id=job.id,
        project_id=job.project_id,
        title=f"Review results: {job.title}",
        summary=f"{len(assets)} file(s) from {workflow.name} on {job.provider_id}",
        details={
            "job_id": job.id,
            "assets": [_review_entry(a) for a in assets],
            "metrics": request.metrics,
        },
        requested_by=worker.label,
    )
    audit.record(
        session,
        worker,
        "job.completed",
        "job",
        job.id,
        {"assets": [a.id for a in assets], "review_approval_id": approval.id},
    )
    storage.remove_staging(settings, job.id)
    return WorkerAck(
        job_id=job.id, status=job.status, assets=[a.id for a in assets], approval_id=approval.id
    )


# -- fail ---------------------------------------------------------------------------------------


def fail(
    session: Session, runtime: Runtime, job_id: str, lease_token: str | None, request: FailRequest
) -> WorkerAck:
    job = _job_for_lease(session, job_id, lease_token)
    if job.status not in LEASED:
        raise LeaseConflict(f"job is {job.status}; the lease is no longer active")
    worker = actors.worker(job.worker_id)
    now = timeutil.utcnow()
    _release_worker(session, job)
    job.error_code = request.error.code
    job.error_message = request.error.message
    job.log_tail = request.log_tail[-50_000:]
    job.lease_token_hash = None
    job.lease_expires_at = None
    job.finished_at = now
    transition(
        session,
        job,
        JobStatus.FAILED,
        worker,
        f"{request.error.code}: {request.error.message}"[:500],
        {"retryable": request.retryable, "attempt": job.attempt},
    )
    if request.retryable and job.attempt < job.max_attempts:
        job.finished_at = None
        transition(
            session,
            job,
            JobStatus.QUEUED,
            SYSTEM,
            f"automatic retry ({job.attempt} of {job.max_attempts} attempts used)",
        )
    storage.remove_staging(runtime.settings, job.id)
    return WorkerAck(job_id=job.id, status=job.status)
