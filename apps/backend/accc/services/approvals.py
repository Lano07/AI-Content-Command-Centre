"""Approval requests: created by the system, decided only by the operator."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc.database.models import Approval
from accc.domain.enums import ApprovalAction, ApprovalStatus
from accc.ids import new_id
from accc.services.errors import NotFound


def create_approval(
    session: Session,
    *,
    action: ApprovalAction,
    subject_type: str,
    subject_id: str,
    project_id: str | None,
    title: str,
    summary: str,
    details: dict[str, Any],
    requested_by: str,
) -> Approval:
    approval = Approval(
        id=new_id("apr"),
        action=action,
        status=ApprovalStatus.PENDING,
        subject_type=subject_type,
        subject_id=subject_id,
        project_id=project_id,
        title=title[:200],
        summary=summary,
        details=details,
        requested_by=requested_by,
    )
    session.add(approval)
    return approval


def get_approval(session: Session, approval_id: str) -> Approval:
    approval = session.get(Approval, approval_id)
    if approval is None:
        raise NotFound(f"approval '{approval_id}' not found")
    return approval


def list_approvals(
    session: Session,
    *,
    status: str | None = None,
    project_id: str | None = None,
    subject_id: str | None = None,
    limit: int = 100,
) -> list[Approval]:
    query = select(Approval).order_by(Approval.requested_at.desc(), Approval.id.desc()).limit(limit)
    if status:
        query = query.where(Approval.status == status)
    if project_id:
        query = query.where(Approval.project_id == project_id)
    if subject_id:
        query = query.where(Approval.subject_id == subject_id)
    return list(session.scalars(query))


def count_pending(session: Session) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Approval)
            .where(Approval.status == ApprovalStatus.PENDING)
        )
        or 0
    )


def pending_for_subject(
    session: Session, action: ApprovalAction, subject_id: str
) -> Approval | None:
    return session.scalar(
        select(Approval).where(
            Approval.action == action,
            Approval.subject_id == subject_id,
            Approval.status == ApprovalStatus.PENDING,
        )
    )
