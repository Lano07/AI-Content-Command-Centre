"""Research sources: where the facts in a script come from."""

from __future__ import annotations

from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Source
from accc.domain.actors import Actor
from accc.ids import new_id
from accc.schemas.pipeline import SourceCreate
from accc.services import audit
from accc.services.errors import Invalid
from accc.services.projects import get_project


def list_sources(session: Session, project_id: str) -> list[Source]:
    return list(
        session.scalars(
            select(Source).where(Source.project_id == project_id).order_by(Source.created_at)
        )
    )


def add_source(session: Session, actor: Actor, project_id: str, data: SourceCreate) -> Source:
    project = get_project(session, project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    parts = urlsplit(data.url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise Invalid("a source needs a web address that starts with http:// or https://")
    today = timeutil.utcnow().date()
    if data.accessed_on and data.accessed_on > today:
        raise Invalid("accessed_on cannot be in the future")
    source = Source(
        id=new_id("src"),
        project_id=project.id,
        url=data.url,
        title=data.title,
        publisher=data.publisher,
        accessed_on=data.accessed_on or today,
        excerpt=data.excerpt,
        notes=data.notes,
        created_by=actor.label,
    )
    session.add(source)
    audit.record(session, actor, "source.added", "project", project.id, {"source_id": source.id})
    return source
