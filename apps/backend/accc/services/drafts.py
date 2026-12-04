"""What scripts and storyboards share: numbered versions, review, superseding.

A draft version never changes once written. A new version replaces the versions still
waiting for review (they become ``superseded`` and their approvals are cancelled). The
operator approves or rejects each version, unless the approval policy switches that
review off, in which case a new version is approved at once and the audit log says why.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Approval, Project, Script, Storyboard
from accc.domain.actors import SYSTEM, Actor
from accc.domain.enums import ApprovalAction, ApprovalStatus, DraftStatus, ProjectStatus
from accc.services import audit
from accc.services.approvals import create_approval
from accc.services.errors import Conflict
from accc.services.runtime import Runtime

Draft = Script | Storyboard


def next_version(session: Session, model: type[Draft], project_id: str) -> int:
    latest = session.scalar(select(func.max(model.version)).where(model.project_id == project_id))
    return (latest or 0) + 1


def supersede_pending(
    session: Session, model: type[Draft], project_id: str, replaced_by: str
) -> list[int]:
    """Mark the project's undecided versions superseded; cancel their approvals."""
    now = timeutil.utcnow()
    replaced: list[int] = []
    pending = session.scalars(
        select(model).where(
            model.project_id == project_id, model.status == DraftStatus.PENDING_APPROVAL
        )
    )
    for draft in pending:
        draft.status = DraftStatus.SUPERSEDED
        draft.decided_at = now
        replaced.append(draft.version)
        approval = session.get(Approval, draft.approval_id) if draft.approval_id else None
        if approval is not None and approval.status == ApprovalStatus.PENDING:
            approval.status = ApprovalStatus.CANCELLED
            approval.decided_by = SYSTEM.label
            approval.decided_at = now
            approval.decision_note = f"superseded by {replaced_by}"
    return replaced


def request_review(
    session: Session,
    runtime: Runtime,
    actor: Actor,
    draft: Draft,
    *,
    action: ApprovalAction,
    project: Project,
    title: str,
    summary: str,
    details: dict[str, Any],
) -> None:
    """Ask the operator to review a new version, or approve it if the policy says so."""
    subject = "script" if isinstance(draft, Script) else "storyboard"
    if runtime.approval_policy.requires(action):
        approval = create_approval(
            session,
            action=action,
            subject_type=subject,
            subject_id=draft.id,
            project_id=project.id,
            title=title,
            summary=summary,
            details=details,
            requested_by=actor.label,
        )
        draft.status = DraftStatus.PENDING_APPROVAL
        draft.approval_id = approval.id
    else:
        draft.status = DraftStatus.APPROVED
        draft.decided_at = timeutil.utcnow()
        audit.record(
            session,
            SYSTEM,
            f"{subject}.approved",
            subject,
            draft.id,
            {"reason": f"approval policy: {action} is switched off", "version": draft.version},
        )
    if project.status in (ProjectStatus.DRAFT, ProjectStatus.CHANGES_REQUESTED):
        project.status = ProjectStatus.IN_PRODUCTION


def decide(draft: Draft | None, kind: str, approved: bool) -> None:
    """Apply the operator's decision to a version waiting for review."""
    if draft is None or draft.status != DraftStatus.PENDING_APPROVAL:
        status = draft.status if draft else "missing"
        raise Conflict(f"the {kind} is not waiting for review (status: {status})")
    draft.status = DraftStatus.APPROVED if approved else DraftStatus.REJECTED
    draft.decided_at = timeutil.utcnow()


def current_approved(session: Session, model: type[Draft], project_id: str) -> Draft | None:
    """The newest approved version: the one later steps build on."""
    return session.scalar(
        select(model)
        .where(model.project_id == project_id, model.status == DraftStatus.APPROVED)
        .order_by(model.version.desc())
        .limit(1)
    )
