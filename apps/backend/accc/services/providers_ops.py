"""Provider switches (operator only) and their effect on waiting jobs."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import Approval, Job, Provider
from accc.domain.actors import Actor
from accc.domain.enums import ApprovalAction, JobStatus, Role
from accc.services import audit
from accc.services.approvals import create_approval, pending_for_subject
from accc.services.errors import Forbidden, NotFound, PolicyDenied
from accc.services.jobs import transition
from accc.services.policy import enable_check, job_decision
from accc.services.runtime import Runtime


def list_providers(session: Session) -> list[Provider]:
    return list(session.scalars(select(Provider).order_by(Provider.in_config.desc(), Provider.id)))


def get_provider(session: Session, provider_id: str) -> Provider:
    provider = session.get(Provider, provider_id)
    if provider is None:
        raise NotFound(f"provider '{provider_id}' not found")
    return provider


def set_enabled(
    session: Session, runtime: Runtime, actor: Actor, provider_id: str, enabled: bool, note: str
) -> tuple[Provider, Approval | None]:
    """Switch a provider on or off. Returns an approval when enabling needs one (trial)."""
    if actor.role != Role.OPERATOR:
        raise Forbidden("only the operator can change providers", code="operator_only")
    provider = get_provider(session, provider_id)
    if not enabled:
        if provider.enabled:
            provider.enabled = False
            audit.record(
                session, actor, "provider.disabled", "provider", provider.id, {"note": note}
            )
        return provider, None
    if provider.enabled:
        return provider, None
    check = enable_check(runtime, provider)
    if not check.decision.allowed:
        raise PolicyDenied(
            f"provider '{provider.id}' cannot be enabled",
            reasons=[r.to_dict() for r in check.decision.reasons],
        )
    if check.needs_approval:
        existing = pending_for_subject(session, ApprovalAction.ENABLE_TRIAL_PROVIDER, provider.id)
        if existing is not None:
            return provider, existing
        approval = create_approval(
            session,
            action=ApprovalAction.ENABLE_TRIAL_PROVIDER,
            subject_type="provider",
            subject_id=provider.id,
            project_id=None,
            title=f"Enable trial provider '{provider.name}'",
            summary="Trial credits can turn into charges. Approve only if no billing is attached.",
            details={
                "provider_id": provider.id,
                "cost_class": provider.cost_class,
                "source": provider.source,
                "note": note,
            },
            requested_by=actor.label,
        )
        audit.record(
            session,
            actor,
            "provider.enable_requested",
            "provider",
            provider.id,
            {"approval_id": approval.id, "note": note},
        )
        return provider, approval
    provider.enabled = True
    audit.record(session, actor, "provider.enabled", "provider", provider.id, {"note": note})
    requeue_waiting_jobs(session, runtime, provider, actor)
    return provider, None


def requeue_waiting_jobs(
    session: Session, runtime: Runtime, provider: Provider, actor: Actor
) -> int:
    """Jobs parked in ``waiting_for_provider`` go back to the queue once the policy allows."""
    count = 0
    waiting = session.scalars(
        select(Job).where(
            Job.provider_id == provider.id, Job.status == JobStatus.WAITING_FOR_PROVIDER
        )
    )
    for job in waiting:
        if job_decision(runtime, job).allowed:
            job.policy_reasons = []
            transition(
                session, job, JobStatus.QUEUED, actor, f"provider '{provider.id}' is usable again"
            )
            count += 1
    return count
