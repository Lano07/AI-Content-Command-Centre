"""Characters and their versions (Milestone 5, ADR-034)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.domain.enums import CharacterStatus
from accc.schemas.characters import (
    CharacterCreate,
    CharacterOut,
    CharacterUpdate,
    CharacterVersionCreate,
    CharacterVersionOut,
    PoseSheetRequest,
)
from accc.schemas.core import JobOut
from accc.security import Principal
from accc.services import characters

router = APIRouter(tags=["characters"])


@router.get("/characters", response_model=list[CharacterOut])
def list_characters(
    request: Request,
    channel_id: str | None = None,
    status: CharacterStatus | None = None,
    _: Principal = Depends(STAFF),
) -> list[CharacterOut]:
    with get_runtime(request).db.read() as session:
        found = characters.list_characters(session, channel_id=channel_id, status=status)
        return [characters.character_out(session, c) for c in found]


@router.post("/characters", response_model=CharacterOut, status_code=201)
def create_character(
    body: CharacterCreate, request: Request, principal: Principal = Depends(STAFF)
) -> CharacterOut:
    """A new character, with a design project where its pose sheets are drawn."""
    with get_runtime(request).db.write() as session:
        character = characters.create_character(session, actor_of(principal), body)
        return characters.character_out(session, character)


@router.get("/characters/{character_id}", response_model=CharacterOut)
def get_character(
    character_id: str, request: Request, _: Principal = Depends(STAFF)
) -> CharacterOut:
    with get_runtime(request).db.read() as session:
        return characters.character_out(session, characters.get_character(session, character_id))


@router.patch("/characters/{character_id}", response_model=CharacterOut)
def update_character(
    character_id: str,
    body: CharacterUpdate,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> CharacterOut:
    with get_runtime(request).db.write() as session:
        character = characters.update_character(session, actor_of(principal), character_id, body)
        return characters.character_out(session, character)


@router.post("/characters/{character_id}/pose-sheets", response_model=JobOut, status_code=201)
def draw_poses(
    character_id: str,
    body: PoseSheetRequest,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> JobOut:
    """Ask SDXL (on Kaggle) for a pose sheet. The job waits for the operator's approval."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        job = characters.draw_poses(session, runtime, actor_of(principal), character_id, body)
        session.flush()
        return JobOut.model_validate(job)


@router.post(
    "/characters/{character_id}/versions", response_model=CharacterVersionOut, status_code=201
)
def create_version(
    character_id: str,
    body: CharacterVersionCreate,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> CharacterVersionOut:
    """A new version naming the approved cut-outs. It waits for the operator's review."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        version = characters.create_version(
            session, runtime, actor_of(principal), character_id, body
        )
        return CharacterVersionOut.model_validate(version)
