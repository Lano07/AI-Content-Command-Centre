"""Where job files live on disk.

    data/staging/<job_id>/attempt-<n>/<filename>        uploads in progress (one attempt)
    data/media/<project_id>/<job_id>/attempt-<n>/<file>  imported assets

Everything stays inside the data folder; paths stored in the database are
relative to ``data/media`` and use forward slashes.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from accc.config import Settings


def staging_dir(settings: Settings, job_id: str, attempt: int) -> Path:
    return settings.staging_path / job_id / f"attempt-{attempt}"


def media_dir(settings: Settings, project_id: str, job_id: str, attempt: int) -> Path:
    return settings.media_path / project_id / job_id / f"attempt-{attempt}"


def remove_staging(settings: Settings, job_id: str) -> None:
    target = settings.staging_path / job_id
    if target.is_dir() and target.resolve().is_relative_to(settings.staging_path.resolve()):
        shutil.rmtree(target, ignore_errors=True)


def resolve_media(settings: Settings, stored_path: str) -> Path:
    """Turn a stored relative path into an absolute path, refusing anything outside media/."""
    root = settings.media_path.resolve()
    candidate = (root / stored_path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("stored path escapes the media folder")
    return candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
