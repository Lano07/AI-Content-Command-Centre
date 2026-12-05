"""AI Studio: the inbox of things to make (ADR-024).

The operator writes requests in the dashboard; Claude Code reads them through the CLI
and starts a project for one. Claude Code may also pitch ideas, which wait until the
operator accepts or declines them. Nothing here calls an AI service.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Project, StudioRequest
from accc.domain.actors import Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import ProjectFormat, RequestKind, RequestStatus, Role
from accc.ids import new_id
from accc.schemas.core import ProjectCreate
from accc.schemas.pipeline import RequestCreate, RequestDecision
from accc.services import audit
from accc.services.channels import get_channel
from accc.services.errors import Conflict, Forbidden, Invalid, NotFound
from accc.services.projects import create_project


def list_requests(
    session: Session,
    *,
    status: str | None = None,
    channel_id: str | None = None,
    project_id: str | None = None,
    limit: int = 200,
) -> list[StudioRequest]:
    query = (
        select(StudioRequest)
        .order_by(StudioRequest.created_at.desc(), StudioRequest.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(StudioRequest.status == status)
    if channel_id:
        query = query.where(StudioRequest.channel_id == channel_id)
    if project_id:
        query = query.where(StudioRequest.project_id == project_id)
    return list(session.scalars(query))


def get_request(session: Session, request_id: str) -> StudioRequest:
    item = session.get(StudioRequest, request_id)
    if item is None:
        raise NotFound(f"request '{request_id}' not found")
    return item


def create_request(session: Session, actor: Actor, data: RequestCreate) -> StudioRequest:
    """The operator's requests are open at once; the agent's pitches wait for the operator."""
    channel = get_channel(session, data.channel_id)
    if channel.archived_at is not None:
        raise Invalid(f"channel '{channel.name}' is archived")
    is_operator = actor.role == Role.OPERATOR
    item = StudioRequest(
        id=new_id("req"),
        channel_id=channel.id,
        kind=RequestKind.REQUEST if is_operator else RequestKind.PITCH,
        status=RequestStatus.OPEN if is_operator else RequestStatus.PROPOSED,
        title=data.title,
        brief=data.brief,
        created_by=actor.label,
    )
    session.add(item)
    audit.record(
        session,
        actor,
        f"request.{item.kind}",
        "request",
        item.id,
        {"title": item.title, "channel_id": channel.id},
    )
    return item


def decide_request(
    session: Session, actor: Actor, request_id: str, decision: RequestDecision
) -> StudioRequest:
    """Accept a pitch (it becomes an open request) or decline a request that has not started."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator can accept or decline requests", code="operator_only")
    item = get_request(session, request_id)
    if decision.decision == "accept":
        if item.status != RequestStatus.PROPOSED:
            raise Conflict(f"only a proposed pitch can be accepted (status: {item.status})")
        item.status = RequestStatus.OPEN
    else:
        if item.status not in (RequestStatus.PROPOSED, RequestStatus.OPEN):
            raise Conflict(f"a request that has started cannot be declined (status: {item.status})")
        item.status = RequestStatus.DECLINED
    item.decided_by = actor.label
    item.decided_at = timeutil.utcnow()
    item.decision_note = decision.note
    audit.record(
        session,
        actor,
        f"request.{'accepted' if decision.decision == 'accept' else 'declined'}",
        "request",
        item.id,
        {"note": decision.note},
    )
    return item


def start_request(session: Session, actor: Actor, request_id: str) -> Project:
    """Start a project for an open request (the agent does this when it picks one up)."""
    item = get_request(session, request_id)
    if item.status != RequestStatus.OPEN:
        raise Conflict(f"only an open request can be started (status: {item.status})")
    # A channel of episodes (kids animation, Milestone 5) says so in its profile.
    wanted = (item.channel.profile or {}).get("format")
    project_format = ProjectFormat.EPISODE if wanted == "episode" else ProjectFormat.SHORT
    project = create_project(
        session,
        actor,
        ProjectCreate(
            channel_id=item.channel_id,
            title=item.title,
            format=project_format,
            brief=item.brief,
        ),
    )
    item.status = RequestStatus.IN_PROGRESS
    item.project_id = project.id
    audit.record(session, actor, "request.started", "request", item.id, {"project_id": project.id})
    return project


def finish_for_project(session: Session, actor: Actor, project_id: str) -> None:
    """The project's video was approved: its request is done."""
    for item in list_requests(session, project_id=project_id):
        if item.status == RequestStatus.IN_PROGRESS:
            item.status = RequestStatus.DONE
            audit.record(session, actor, "request.done", "request", item.id, {})
