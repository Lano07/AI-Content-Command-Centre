"""Append-only audit log for decisions and configuration changes."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import AuditEvent
from accc.domain.actors import Actor


def record(
    session: Session,
    actor: Actor | str,
    action: str,
    subject_type: str,
    subject_id: str,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor=actor.label if isinstance(actor, Actor) else actor,
        action=action,
        subject_type=subject_type,
        subject_id=subject_id,
        details=details or {},
    )
    session.add(event)
    return event


def list_events(
    session: Session,
    *,
    subject_id: str | None = None,
    limit: int = 100,
    before_id: int | None = None,
) -> list[AuditEvent]:
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if subject_id:
        query = query.where(AuditEvent.subject_id == subject_id)
    if before_id:
        query = query.where(AuditEvent.id < before_id)
    return list(session.scalars(query))
