from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.schemas.core import ChannelCreate, ChannelOut, ChannelUpdate
from accc.security import Principal
from accc.services import channels

router = APIRouter(prefix="/channels", tags=["channels"])


@router.get("", response_model=list[ChannelOut])
def list_channels(
    request: Request, include_archived: bool = False, _: Principal = Depends(STAFF)
) -> list[ChannelOut]:
    with get_runtime(request).db.read() as session:
        rows = channels.list_channels(session, include_archived=include_archived)
        return [ChannelOut.model_validate(r) for r in rows]


@router.post("", response_model=ChannelOut, status_code=201)
def create_channel(
    body: ChannelCreate, request: Request, principal: Principal = Depends(OPERATOR_ONLY)
) -> ChannelOut:
    """Operator only: a channel's monetisation setting drives the licence policy."""
    with get_runtime(request).db.write() as session:
        channel = channels.create_channel(session, actor_of(principal), body)
        session.flush()
        return ChannelOut.model_validate(channel)


@router.get("/{channel_id}", response_model=ChannelOut)
def get_channel(channel_id: str, request: Request, _: Principal = Depends(STAFF)) -> ChannelOut:
    with get_runtime(request).db.read() as session:
        return ChannelOut.model_validate(channels.get_channel(session, channel_id))


@router.patch("/{channel_id}", response_model=ChannelOut)
def update_channel(
    channel_id: str,
    body: ChannelUpdate,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> ChannelOut:
    with get_runtime(request).db.write() as session:
        channel = channels.update_channel(session, actor_of(principal), channel_id, body)
        session.flush()
        return ChannelOut.model_validate(channel)
