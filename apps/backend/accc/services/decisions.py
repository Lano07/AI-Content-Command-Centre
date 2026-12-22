"""What happens when the operator approves or rejects a request.

Only the operator role may decide (``accc.domain.approvals.can_decide``). The
rule is enforced here, in the service, not only in the HTTP layer.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Approval, Asset, Job, Provider
from accc.domain.actors import Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import (
    ApprovalAction,
    ApprovalStatus,
    AssetStatus,
    JobStatus,
    ProjectStatus,
)
from accc.schemas.core import ApprovalDecision
from accc.services import audit, editorial, studio
from accc.services.approvals import get_approval
from accc.services.assets import is_finished_video
from accc.services.characters import decide_character
from accc.services.errors import Conflict, Forbidden, PolicyDenied
from accc.services.jobs import block_by_policy, transition
from accc.services.policy import enable_check, job_decision
from accc.services.productions import production_for_job
from accc.services.providers_ops import requeue_waiting_jobs
from accc.services.runtime import Runtime
from accc.services.scripts import decide_script
from accc.services.storyboards import decide_storyboard
from accc.services.uploads import decide_upload

Handler = Callable[[Session, Runtime, Actor, Approval, bool], None]


def _run_generation(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    job = session.get(Job, approval.subject_id)
    if job is None or job.status != JobStatus.AWAITING_APPROVAL:
        status = job.status if job else "missing"
        raise Conflict(f"job is not awaiting approval (status: {status})")
    if not approved:
        job.cancel_reason = f"generation rejected: {approval.decision_note}".rstrip(": ")
        job.finished_at = timeutil.utcnow()
        transition(session, job, JobStatus.CANCELLED, actor, job.cancel_reason)
        return
    decision = job_decision(runtime, job)
    if not decision.allowed:
        # Things changed since the request (e.g. the provider was disabled): policy still wins.
        block_by_policy(session, job, decision, actor, "at approval")
        return
    transition(
        session,
        job,
        JobStatus.QUEUED,
        actor,
        f"generation approved by {actor.label}",
        {"approval_id": approval.id},
    )


def _accept_result(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    job = session.get(Job, approval.subject_id)
    if job is None or job.status != JobStatus.COMPLETED:
        raise Conflict("results can only be reviewed for completed jobs")
    now = timeutil.utcnow()
    new_status = AssetStatus.APPROVED if approved else AssetStatus.REJECTED
    assets = list(
        session.scalars(
            select(Asset).where(Asset.job_id == job.id, Asset.status == AssetStatus.PENDING_REVIEW)
        )
    )
    videos = [asset for asset in assets if is_finished_video(asset)]
    if approved:
        # A finished video needs its editorial checklist first (ADR-028).
        for video in videos:
            editorial.require_complete(session, video)
    for asset in assets:
        asset.status = new_status
        asset.decided_at = now
    if videos and production_for_job(session, job.id) is not None:
        if approved:
            job.project.status = ProjectStatus.APPROVED
            studio.finish_for_project(session, actor, job.project_id)
        else:
            job.project.status = ProjectStatus.CHANGES_REQUESTED


def _enable_trial_provider(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    provider = session.get(Provider, approval.subject_id)
    if provider is None:
        raise Conflict("provider no longer exists")
    if not approved:
        return
    check = enable_check(runtime, provider)
    if not check.decision.allowed or not check.needs_approval:
        raise PolicyDenied(
            "provider facts changed since the request; it can no longer be enabled this way",
            reasons=[r.to_dict() for r in check.decision.reasons],
        )
    provider.enabled = True
    audit.record(
        session,
        actor,
        "provider.enabled",
        "provider",
        provider.id,
        {"approval_id": approval.id, "cost_class": provider.cost_class},
    )
    requeue_waiting_jobs(session, runtime, provider, actor)


HANDLERS: dict[str, Handler] = {
    ApprovalAction.RUN_GENERATION: _run_generation,
    ApprovalAction.ACCEPT_RESULT: _accept_result,
    ApprovalAction.ENABLE_TRIAL_PROVIDER: _enable_trial_provider,
    ApprovalAction.APPROVE_SCRIPT: decide_script,
    ApprovalAction.APPROVE_STORYBOARD: decide_storyboard,
    ApprovalAction.UPLOAD_PRIVATE: decide_upload,
    ApprovalAction.APPROVE_CHARACTER: decide_character,
}


def decide(
    session: Session, runtime: Runtime, actor: Actor, approval_id: str, decision: ApprovalDecision
) -> Approval:
    if not can_decide(actor.role):
        raise Forbidden("only the operator can decide approvals", code="operator_only")
    approval = get_approval(session, approval_id)
    if approval.status != ApprovalStatus.PENDING:
        raise Conflict(f"approval is already {approval.status}")
    handler = HANDLERS.get(approval.action)
    if handler is None:
        raise Conflict(f"'{approval.action}' approvals cannot be decided in this version")
    approved = decision.decision == "approve"
    approval.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    approval.decided_by = actor.label
    approval.decided_at = timeutil.utcnow()
    approval.decision_note = decision.note
    handler(session, runtime, actor, approval, approved)
    audit.record(
        session,
        actor,
        f"approval.{approval.status}",
        approval.subject_type,
        approval.subject_id,
        {"approval_id": approval.id, "action": approval.action, "note": decision.note},
    )
    return approval
