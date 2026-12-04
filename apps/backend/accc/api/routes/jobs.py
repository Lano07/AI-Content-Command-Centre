from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from accc.api.deps import STAFF, actor_of, get_runtime
from accc.database.models import JobEvent
from accc.domain.enums import JobStatus
from accc.schemas.core import AssetOut, JobCancel, JobCreate, JobDetailOut, JobEventOut, JobOut
from accc.security import Principal
from accc.services import assets, jobs

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
def list_jobs(
    request: Request,
    status: list[JobStatus] | None = Query(default=None),
    project_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(STAFF),
) -> list[JobOut]:
    with get_runtime(request).db.read() as session:
        rows = jobs.list_jobs(
            session,
            status=[s.value for s in status] if status else None,
            project_id=project_id,
            limit=limit,
        )
        return [JobOut.model_validate(r) for r in rows]


@router.post("", response_model=JobOut, status_code=201)
def create_job(body: JobCreate, request: Request, principal: Principal = Depends(STAFF)) -> JobOut:
    """Create a job. Check ``status``: it may be ``blocked_by_policy`` with ``policy_reasons``."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        job = jobs.create_job(session, runtime, actor_of(principal), body)
        session.flush()
        return JobOut.model_validate(job)


@router.get("/{job_id}", response_model=JobDetailOut)
def get_job(job_id: str, request: Request, _: Principal = Depends(STAFF)) -> JobDetailOut:
    with get_runtime(request).db.read() as session:
        job = jobs.get_job(session, job_id)
        events = session.scalars(
            select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id)
        )
        return JobDetailOut(
            **JobOut.model_validate(job).model_dump(),
            events=[JobEventOut.model_validate(e) for e in events],
            assets=[AssetOut.model_validate(a) for a in assets.list_assets(session, job_id=job_id)],
            log_tail=job.log_tail,
        )


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    job_id: str,
    request: Request,
    body: JobCancel | None = None,
    principal: Principal = Depends(STAFF),
) -> JobOut:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        job = jobs.cancel_job(
            session, runtime, actor_of(principal), job_id, body.reason if body else ""
        )
        return JobOut.model_validate(job)


@router.post("/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: str, request: Request, principal: Principal = Depends(STAFF)) -> JobOut:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        job = jobs.retry_job(session, runtime, actor_of(principal), job_id)
        return JobOut.model_validate(job)
