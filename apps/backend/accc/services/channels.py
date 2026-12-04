"""Channels: the YouTube channels (or other outlets) content is made for."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Channel
from accc.domain.actors import Actor
from accc.ids import new_id
from accc.schemas.core import ChannelCreate, ChannelUpdate
from accc.services import audit
from accc.services.errors import Conflict, Invalid, NotFound


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:64].strip("-") or "channel"


def create_channel(session: Session, actor: Actor, data: ChannelCreate) -> Channel:
    slug = data.slug or slugify(data.name)
    if session.scalar(select(Channel.id).where(Channel.slug == slug)):
        raise Conflict(f"a channel with slug '{slug}' already exists", code="duplicate_slug")
    channel = Channel(
        id=new_id("chn"),
        slug=slug,
        name=data.name,
        kind=data.kind,
        audience=data.audience,
        monetised=data.monetised,
        language=data.language,
        description=data.description,
        profile=data.profile,
    )
    session.add(channel)
    audit.record(
        session,
        actor,
        "channel.created",
        "channel",
        channel.id,
        {"name": channel.name, "kind": channel.kind, "monetised": channel.monetised},
    )
    return channel


def list_channels(session: Session, *, include_archived: bool = False) -> list[Channel]:
    query = select(Channel).order_by(Channel.name)
    if not include_archived:
        query = query.where(Channel.archived_at.is_(None))
    return list(session.scalars(query))


def get_channel(session: Session, channel_id: str) -> Channel:
    channel = session.get(Channel, channel_id)
    if channel is None:
        raise NotFound(f"channel '{channel_id}' not found")
    return channel


def update_channel(
    session: Session, actor: Actor, channel_id: str, changes: ChannelUpdate
) -> Channel:
    channel = get_channel(session, channel_id)
    updates = changes.model_dump(exclude_unset=True)
    archived = updates.pop("archived", None)
    recorded: dict[str, object] = {}
    for field, value in updates.items():
        if value is None:
            raise Invalid(f"'{field}' cannot be null")
        if getattr(channel, field) != value:
            recorded[field] = {"from": getattr(channel, field), "to": value}
            setattr(channel, field, value)
    if archived is not None and archived != (channel.archived_at is not None):
        channel.archived_at = timeutil.utcnow() if archived else None
        recorded["archived"] = archived
    if recorded:
        audit.record(session, actor, "channel.updated", "channel", channel.id, recorded)
    return channel
