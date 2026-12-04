"""AI Studio: the request inbox (ADR-024)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.domain.enums import RequestStatus
from accc.schemas.core import ProjectOut
from accc.schemas.pipeline import RequestCreate, RequestDecision, RequestOut
from accc.security import Principal
from accc.services import studio

router = APIRouter(prefix="/requests", tags=["studio"])


@router.get("", response_model=list[RequestOut])
def list_requests(
    request: Request,
    status: RequestStatus | None = None,
    channel_id: str | None = None,
    _: Principal = Depends(STAFF),
) -> list[RequestOut]:
    with get_runtime(request).db.read() as session:
        rows = studio.list_requests(session, status=status, channel_id=channel_id)
        return [RequestOut.model_validate(r) for r in rows]


@router.post("", response_model=RequestOut, status_code=201)
def create_request(
    body: RequestCreate, request: Request, principal: Principal = Depends(STAFF)
) -> RequestOut:
    """The operator's requests are open at once; the agent's become pitches to accept."""
    with get_runtime(request).db.write() as session:
        item = studio.create_request(session, actor_of(principal), body)
        session.flush()
        return RequestOut.model_validate(item)


@router.get("/{request_id}", response_model=RequestOut)
def get_request(request_id: str, request: Request, _: Principal = Depends(STAFF)) -> RequestOut:
    with get_runtime(request).db.read() as session:
        return RequestOut.model_validate(studio.get_request(session, request_id))


@router.post("/{request_id}/decision", response_model=RequestOut)
def decide_request(
    request_id: str,
    body: RequestDecision,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> RequestOut:
    with get_runtime(request).db.write() as session:
        item = studio.decide_request(session, actor_of(principal), request_id, body)
        session.flush()
        return RequestOut.model_validate(item)


@router.post("/{request_id}/start", response_model=ProjectOut, status_code=201)
def start_request(
    request_id: str, request: Request, principal: Principal = Depends(STAFF)
) -> ProjectOut:
    """Start a project for an open request."""
    with get_runtime(request).db.write() as session:
        project = studio.start_request(session, actor_of(principal), request_id)
        session.flush()
        return ProjectOut.model_validate(project)
