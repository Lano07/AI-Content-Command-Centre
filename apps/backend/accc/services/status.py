"""Numbers for the dashboard's overview page."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc import __version__, timeutil
from accc.database.migrate import current_revision
from accc.database.models import Provider
from accc.schemas.system import SystemStatusOut
from accc.services import approvals, jobs, worker
from accc.services.runtime import Runtime


def system_status(session: Session, runtime: Runtime) -> SystemStatusOut:
    settings = runtime.settings
    workers_online = sum(1 for _, online in worker.list_workers(session) if online)
    providers_enabled = (
        session.scalar(select(func.count()).select_from(Provider).where(Provider.enabled.is_(True)))
        or 0
    )
    return SystemStatusOut(
        version=__version__,
        environment=settings.environment,
        server_time=timeutil.utcnow(),
        started_at=runtime.started_at,
        database_revision=current_revision(runtime.db.engine),
        job_counts=jobs.count_by_status(session),
        pending_approvals=approvals.count_pending(session),
        workers_online=workers_online,
        providers_enabled=providers_enabled,
        approval_policy=runtime.approval_policy.as_dict(),  # type: ignore[arg-type]
        limits={
            "lease_seconds": settings.lease_seconds,
            "heartbeat_interval_seconds": settings.heartbeat_interval_seconds,
            "max_job_attempts": settings.max_job_attempts,
            "max_upload_bytes": settings.max_upload_bytes,
            "provider_verification_max_age_days": settings.provider_verification_max_age_days,
        },
    )
