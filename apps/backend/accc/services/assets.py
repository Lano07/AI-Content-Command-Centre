"""Assets: files produced by jobs, stored under data/media."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import Asset
from accc.domain.enums import AssetKind
from accc.domain.files import FINISHED_VIDEO_ROLE
from accc.services import storage
from accc.services.errors import NotFound
from accc.services.runtime import Runtime


def list_assets(
    session: Session,
    *,
    project_id: str | None = None,
    job_id: str | None = None,
    status: str | None = None,
    kind: str | None = None,
    role: str | None = None,
    limit: int = 200,
) -> list[Asset]:
    query = select(Asset).order_by(Asset.created_at.desc(), Asset.id).limit(limit)
    if kind:
        query = query.where(Asset.kind == kind)
    if role:
        query = query.where(Asset.role == role)
    if project_id:
        query = query.where(Asset.project_id == project_id)
    if job_id:
        query = query.where(Asset.job_id == job_id)
    if status:
        query = query.where(Asset.status == status)
    return list(session.scalars(query))


def get_asset(session: Session, asset_id: str) -> Asset:
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFound(f"asset '{asset_id}' not found")
    return asset


def is_finished_video(asset: Asset) -> bool:
    """A rendered video, not one of the scene clips it was made from."""
    return asset.kind == AssetKind.VIDEO and asset.role == FINISHED_VIDEO_ROLE


def asset_path(runtime: Runtime, asset: Asset) -> Path:
    try:
        path = storage.resolve_media(runtime.settings, asset.stored_path)
    except ValueError:
        raise NotFound("asset file is not available") from None
    if not path.is_file():
        raise NotFound("asset file is missing from the data folder")
    return path
