"""Projects: one piece of content (a Short, an episode, a clip) for a channel."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Project
from accc.domain.actors import Actor
from accc.ids import new_id
from accc.schemas.core import ProjectCreate, ProjectUpdate
from accc.services import audit
from accc.services.channels import get_channel
from accc.services.errors import Invalid, NotFound


def create_project(session: Session, actor: Actor, data: ProjectCreate) -> Project:
    channel = get_channel(session, data.channel_id)
    if channel.archived_at is not None:
        raise Invalid(f"channel '{channel.name}' is archived")
    project = Project(
        id=new_id("prj"),
        channel_id=channel.id,
        title=data.title,
        format=data.format,
        brief=data.brief,
        created_by=actor.label,
    )
    session.add(project)
    audit.record(
        session,
        actor,
        "project.created",
        "project",
        project.id,
        {"title": project.title, "channel_id": channel.id},
    )
    return project


def list_projects(
    session: Session,
    *,
    channel_id: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
    limit: int = 200,
) -> list[Project]:
    query = select(Project).order_by(Project.created_at.desc()).limit(limit)
    if channel_id:
        query = query.where(Project.channel_id == channel_id)
    if status:
        query = query.where(Project.status == status)
    if not include_archived:
        query = query.where(Project.archived_at.is_(None))
    return list(session.scalars(query))


def get_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFound(f"project '{project_id}' not found")
    return project


def update_project(
    session: Session, actor: Actor, project_id: str, changes: ProjectUpdate
) -> Project:
    project = get_project(session, project_id)
    updates = changes.model_dump(exclude_unset=True)
    archived = updates.pop("archived", None)
    recorded: dict[str, object] = {}
    for field, value in updates.items():
        if value is None:
            raise Invalid(f"'{field}' cannot be null")
        if getattr(project, field) != value:
            recorded[field] = {"from": getattr(project, field), "to": value}
            setattr(project, field, value)
    if archived is not None and archived != (project.archived_at is not None):
        project.archived_at = timeutil.utcnow() if archived else None
        recorded["archived"] = archived
    if recorded:
        audit.record(session, actor, "project.updated", "project", project.id, recorded)
    return project
