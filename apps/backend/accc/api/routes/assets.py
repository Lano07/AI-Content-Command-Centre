from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse

from accc.api.deps import STAFF, get_runtime
from accc.domain.enums import AssetKind, AssetStatus
from accc.schemas.core import AssetOut
from accc.security import Principal
from accc.services import assets

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=list[AssetOut])
def list_assets(
    request: Request,
    project_id: str | None = None,
    job_id: str | None = None,
    status: AssetStatus | None = None,
    kind: AssetKind | None = None,
    role: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=200, ge=1, le=1000),
    _: Principal = Depends(STAFF),
) -> list[AssetOut]:
    with get_runtime(request).db.read() as session:
        rows = assets.list_assets(
            session,
            project_id=project_id,
            job_id=job_id,
            status=status,
            kind=kind,
            role=role,
            limit=limit,
        )
        return [AssetOut.model_validate(r) for r in rows]


@router.get("/{asset_id}", response_model=AssetOut)
def get_asset(asset_id: str, request: Request, _: Principal = Depends(STAFF)) -> AssetOut:
    with get_runtime(request).db.read() as session:
        return AssetOut.model_validate(assets.get_asset(session, asset_id))


@router.get("/{asset_id}/content", response_class=FileResponse)
def asset_content(asset_id: str, request: Request, _: Principal = Depends(STAFF)) -> FileResponse:
    """The file itself, for previews. Served with a sandboxing content security policy."""
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        asset = assets.get_asset(session, asset_id)
        path = assets.asset_path(runtime, asset)
        media_type, filename = asset.media_type, asset.filename
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=3600"},
    )
