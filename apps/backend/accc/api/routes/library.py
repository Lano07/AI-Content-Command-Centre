"""The creative library: music with recorded licences (ADR-027)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.domain.enums import LibraryKind, LibraryStatus
from accc.schemas.core import AssetOut
from accc.schemas.pipeline import LibraryItemOut, LibraryItemUpdate, MusicChoice
from accc.security import Principal
from accc.services import library, storage
from accc.services.worker import UploadTarget, receive_upload

router = APIRouter(tags=["library"])


@router.get("/library", response_model=list[LibraryItemOut])
def list_items(
    request: Request,
    status: LibraryStatus | None = None,
    kind: LibraryKind | None = None,
    _: Principal = Depends(STAFF),
) -> list[LibraryItemOut]:
    with get_runtime(request).db.read() as session:
        return [library.item_out(i) for i in library.list_items(session, status=status, kind=kind)]


@router.put("/library/files/{filename}", response_model=LibraryItemOut, status_code=201)
async def add_item(
    filename: str,
    request: Request,
    meta: str = Query(max_length=8000, description="The track's details as JSON"),
    sha256: str | None = Header(default=None, alias="X-ACCC-SHA256"),
    content_type: str | None = Header(default=None),
    principal: Principal = Depends(OPERATOR_ONLY),
) -> LibraryItemOut:
    """Add a music track (raw bytes) with its licence record. Only the operator adds tracks."""
    runtime = get_runtime(request)
    details = library.parse_meta(meta)
    item_id, path, media_type = await run_in_threadpool(
        library.prepare_upload, runtime.settings, filename, content_type
    )
    try:
        received = await receive_upload(
            UploadTarget(path=path, max_bytes=library.MAX_MUSIC_BYTES),
            request.stream(),
            sha256,
            media_type,
        )

        def finish() -> LibraryItemOut:
            with runtime.db.write() as session:
                item = library.create_item(
                    session,
                    runtime.settings,
                    actor_of(principal),
                    item_id,
                    path,
                    media_type,
                    received.size,
                    received.sha256,
                    details,
                )
                session.flush()
                return library.item_out(item)

        return await run_in_threadpool(finish)
    except BaseException:
        library.discard_upload(runtime.settings, item_id)
        raise


@router.get("/library/{item_id}", response_model=LibraryItemOut)
def get_item(item_id: str, request: Request, _: Principal = Depends(STAFF)) -> LibraryItemOut:
    with get_runtime(request).db.read() as session:
        return library.item_out(library.get_item(session, item_id))


@router.patch("/library/{item_id}", response_model=LibraryItemOut)
def update_item(
    item_id: str,
    body: LibraryItemUpdate,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> LibraryItemOut:
    with get_runtime(request).db.write() as session:
        item = library.update_item(session, actor_of(principal), item_id, body)
        session.flush()
        return library.item_out(item)


@router.get("/library/{item_id}/content", response_class=FileResponse)
def item_content(item_id: str, request: Request, _: Principal = Depends(STAFF)) -> FileResponse:
    """The track itself, for listening. Served with a sandboxing content security policy."""
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        item = library.get_item(session, item_id)
        path = storage.resolve_media(runtime.settings, item.stored_path)
        media_type, filename = item.media_type, item.filename
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.post("/projects/{project_id}/music", response_model=AssetOut, status_code=201)
def add_music(
    project_id: str, body: MusicChoice, request: Request, principal: Principal = Depends(STAFF)
) -> AssetOut:
    """Copy a library track into the project as an approved music file (licence permitting)."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        asset = library.add_to_project(
            session, runtime.settings, actor_of(principal), project_id, body.library_item_id
        )
        session.flush()
        return AssetOut.model_validate(asset)
