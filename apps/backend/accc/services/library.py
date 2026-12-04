"""The creative library: music you collected, each track with the licence it came with (ADR-027).

Only the operator adds tracks (the operator vouches for the licence record). Adding a track
to a project copies it into the project as an approved ``music`` file, so a video can use
it as an input; the licence rules are checked when it is added and again on every job that
uses it (``accc.domain.policy.check_library_licence``).
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.config import Settings
from accc.database.models import Asset, LibraryItem
from accc.domain.actors import Actor
from accc.domain.enums import AssetStatus, CommercialUse, LibraryKind, LibraryStatus
from accc.domain.files import filename_problem, media_type_problem
from accc.domain.policy import check_library_licence
from accc.ids import new_id
from accc.schemas.common import Schema
from accc.schemas.pipeline import LibraryItemOut, LibraryItemUpdate
from accc.services import audit, storage
from accc.services.errors import Invalid, NotFound, PolicyDenied
from accc.services.policy import channel_facts, library_facts
from accc.services.projects import get_project

MUSIC_TYPES = ("audio/mpeg", "audio/wav")
MAX_MUSIC_BYTES = 50 * 1024 * 1024


class LibraryItemCreate(Schema):
    """What the operator records about a track when adding it (sent as the ``meta`` query)."""

    title: str = Field(min_length=1, max_length=200)
    licence: str = Field(min_length=1, max_length=120)
    commercial_use: CommercialUse
    source_url: str = Field(min_length=8, max_length=2000)
    attribution: str = Field(default="", max_length=1000)
    author: str = Field(default="", max_length=200)
    verified_on: date | None = None
    notes: str = Field(default="", max_length=2000)


def parse_meta(raw: str) -> LibraryItemCreate:
    try:
        meta = LibraryItemCreate.model_validate_json(raw)
    except ValidationError as error:
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise Invalid(
            "the track's details are invalid", code="invalid_meta", problems=problems
        ) from None
    parts = urlsplit(meta.source_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise Invalid("source_url must be a web address (http:// or https://)", code="invalid_meta")
    if meta.verified_on and meta.verified_on > timeutil.utcnow().date():
        raise Invalid("verified_on cannot be in the future", code="invalid_meta")
    return meta


def library_folder(settings: Settings, item_id: str) -> Path:
    return settings.media_path / "library" / item_id


def prepare_upload(
    settings: Settings, filename: str, media_type: str | None
) -> tuple[str, Path, str]:
    """Check the file's name and type before receiving it; returns (item id, path, type)."""
    problem = filename_problem(filename)
    if problem:
        raise Invalid(problem, code="invalid_filename")
    kind = (media_type or "").split(";")[0].strip().lower()
    if kind not in MUSIC_TYPES:
        raise Invalid(
            "music must be an MP3 (audio/mpeg) or WAV (audio/wav) file", code="invalid_type"
        )
    problem = media_type_problem(filename, kind)
    if problem:
        raise Invalid(problem, code="invalid_type")
    item_id = new_id("lib")
    folder = library_folder(settings, item_id)
    folder.mkdir(parents=True, exist_ok=False)
    return item_id, folder / filename, kind


def discard_upload(settings: Settings, item_id: str) -> None:
    shutil.rmtree(library_folder(settings, item_id), ignore_errors=True)


def create_item(
    session: Session,
    settings: Settings,
    actor: Actor,
    item_id: str,
    path: Path,
    media_type: str,
    size: int,
    sha256: str,
    meta: LibraryItemCreate,
) -> LibraryItem:
    item = LibraryItem(
        id=item_id,
        kind=LibraryKind.MUSIC,
        title=meta.title,
        filename=path.name,
        stored_path=path.relative_to(settings.media_path).as_posix(),
        media_type=media_type,
        size_bytes=size,
        sha256=sha256,
        licence=meta.licence,
        commercial_use=meta.commercial_use,
        attribution=meta.attribution,
        source_url=meta.source_url,
        author=meta.author,
        verified_on=meta.verified_on,
        notes=meta.notes,
        status=LibraryStatus.ACTIVE,
        created_by=actor.label,
    )
    session.add(item)
    audit.record(
        session,
        actor,
        "library.added",
        "library_item",
        item.id,
        {
            "title": meta.title,
            "licence": meta.licence,
            "commercial_use": str(meta.commercial_use),
            "source_url": meta.source_url,
        },
    )
    return item


def list_items(
    session: Session, *, status: str | None = None, kind: str | None = None
) -> list[LibraryItem]:
    query = select(LibraryItem).order_by(LibraryItem.created_at.desc(), LibraryItem.id.desc())
    if status:
        query = query.where(LibraryItem.status == status)
    if kind:
        query = query.where(LibraryItem.kind == kind)
    return list(session.scalars(query))


def get_item(session: Session, item_id: str) -> LibraryItem:
    item = session.get(LibraryItem, item_id)
    if item is None:
        raise NotFound(f"library item '{item_id}' not found")
    return item


def item_out(item: LibraryItem) -> LibraryItemOut:
    data = {column.key: getattr(item, column.key) for column in LibraryItem.__table__.columns}
    return LibraryItemOut.model_validate({**data, "content_url": f"/api/library/{item.id}/content"})


def update_item(
    session: Session, actor: Actor, item_id: str, data: LibraryItemUpdate
) -> LibraryItem:
    item = get_item(session, item_id)
    changes = data.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(item, key, value)
    if changes:
        audit.record(session, actor, "library.updated", "library_item", item.id, changes)
    return item


def add_to_project(
    session: Session, settings: Settings, actor: Actor, project_id: str, item_id: str
) -> Asset:
    """Copy a track into the project as an approved music file, if its licence allows."""
    project = get_project(session, project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    item = get_item(session, item_id)
    if item.status != LibraryStatus.ACTIVE:
        raise Invalid(f"'{item.title}' is retired from the library", code="retired")
    decision = check_library_licence(library_facts(item), channel_facts(project.channel))
    if not decision.allowed:
        raise PolicyDenied(
            decision.reasons[0].message,
            code="licence_refused",
            reasons=[r.to_dict() for r in decision.reasons],
        )
    source = storage.resolve_media(settings, item.stored_path)
    asset_id = new_id("ast")
    target = settings.media_path / project.id / "library" / asset_id / item.filename
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    now = timeutil.utcnow()
    asset = Asset(
        id=asset_id,
        project_id=project.id,
        job_id=None,
        kind="audio",
        role="music",
        status=AssetStatus.APPROVED,
        filename=item.filename,
        stored_path=target.relative_to(settings.media_path).as_posix(),
        media_type=item.media_type,
        size_bytes=item.size_bytes,
        sha256=item.sha256,
        meta={
            "library_item_id": item.id,
            "title": item.title,
            "licence": item.licence,
            "commercial_use": item.commercial_use,
            "attribution": item.attribution,
            "source_url": item.source_url,
            "author": item.author,
            "warnings": [w.to_dict() for w in decision.warnings],
        },
        decided_at=now,
    )
    session.add(asset)
    audit.record(
        session,
        actor,
        "library.used",
        "project",
        project.id,
        {"library_item_id": item.id, "asset_id": asset.id},
    )
    return asset
