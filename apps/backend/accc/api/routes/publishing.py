"""YouTube connections and private uploads (Milestone 6, ADR-031)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.domain.enums import UploadStatus
from accc.schemas.publishing import SignInOut, UploadCreate, UploadOut, YouTubeStatusOut
from accc.security import Principal
from accc.services import uploads, youtube_accounts
from accc.services.channels import get_channel

router = APIRouter(tags=["publishing"])


@router.get("/youtube", response_model=YouTubeStatusOut)
def youtube_status(request: Request, _: Principal = Depends(STAFF)) -> YouTubeStatusOut:
    """Is YouTube set up, and which channels are connected. Never includes a token."""
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        return youtube_accounts.status(session, runtime)


@router.post("/channels/{channel_id}/youtube/sign-in", response_model=SignInOut)
def start_sign_in(
    channel_id: str, request: Request, principal: Principal = Depends(OPERATOR_ONLY)
) -> SignInOut:
    """Start connecting a channel: returns Google's consent page for the operator's browser."""
    url = youtube_accounts.start_sign_in(get_runtime(request), actor_of(principal), channel_id)
    return SignInOut(authorization_url=url)


@router.get("/youtube/callback", include_in_schema=False)
def finish_sign_in(
    request: Request,
    state: str = Query(default="", max_length=200),
    code: str | None = Query(default=None, max_length=2048),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """Where Google sends the browser back. No sign-in cookie arrives here (it is SameSite
    strict), so the single-use ``state`` from the operator's own request is what counts."""
    outcome, channel_id = youtube_accounts.finish_sign_in(get_runtime(request), state, code, error)
    query = {"youtube": outcome, **({"channel": channel_id} if channel_id else {})}
    return RedirectResponse(
        f"/channels?{urlencode(query)}", status_code=303, headers={"Cache-Control": "no-store"}
    )


@router.delete("/channels/{channel_id}/youtube", status_code=204)
def disconnect(
    channel_id: str, request: Request, principal: Principal = Depends(OPERATOR_ONLY)
) -> Response:
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        get_channel(session, channel_id)
    youtube_accounts.disconnect(runtime, actor_of(principal), channel_id)
    return Response(status_code=204)


@router.get("/uploads", response_model=list[UploadOut])
def list_uploads(
    request: Request,
    project_id: str | None = None,
    asset_id: str | None = None,
    status: UploadStatus | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(STAFF),
) -> list[UploadOut]:
    with get_runtime(request).db.read() as session:
        found = uploads.list_uploads(
            session, project_id=project_id, asset_id=asset_id, status=status, limit=limit
        )
        return [uploads.upload_out(u) for u in found]


@router.post("/uploads", response_model=UploadOut, status_code=201)
def prepare_upload(
    body: UploadCreate, request: Request, principal: Principal = Depends(STAFF)
) -> UploadOut:
    """Prepare a private upload of an approved video. The operator approves it before it runs."""
    with get_runtime(request).db.write() as session:
        return uploads.upload_out(uploads.prepare(session, actor_of(principal), body))


@router.get("/uploads/{upload_id}", response_model=UploadOut)
def get_upload(upload_id: str, request: Request, _: Principal = Depends(STAFF)) -> UploadOut:
    with get_runtime(request).db.read() as session:
        return uploads.upload_out(uploads.get_upload(session, upload_id))


@router.post("/uploads/{upload_id}/retry", response_model=UploadOut)
def retry_upload(
    upload_id: str, request: Request, principal: Principal = Depends(OPERATOR_ONLY)
) -> UploadOut:
    with get_runtime(request).db.write() as session:
        return uploads.upload_out(uploads.retry(session, actor_of(principal), upload_id))


@router.post("/uploads/{upload_id}/cancel", response_model=UploadOut)
def cancel_upload(
    upload_id: str, request: Request, principal: Principal = Depends(OPERATOR_ONLY)
) -> UploadOut:
    with get_runtime(request).db.write() as session:
        return uploads.upload_out(uploads.cancel(session, actor_of(principal), upload_id))


@router.post("/uploads/{upload_id}/check", response_model=UploadOut)
def check_upload(upload_id: str, request: Request, _: Principal = Depends(STAFF)) -> UploadOut:
    """Ask YouTube how the uploaded video is processing."""
    return uploads.upload_out(uploads.check(get_runtime(request), upload_id))
