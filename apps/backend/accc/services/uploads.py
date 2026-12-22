"""Private uploads to YouTube: prepare, approve, upload, follow (ADR-031).

1. The agent (or the operator) prepares an upload of a video the operator approved: title,
   description and tags. The audience comes from the channel, the AI label from the
   editorial checklist, and the credit lines from the music's licences.
2. The operator approves it (``upload_private`` is a locked action: always asked).
3. The uploader, a background task of ``accc serve``, sends it to YouTube as a private
   video. A dropped connection resumes the same upload; a failure Google calls temporary
   is tried again later, a few times; anything else stops with a message.
4. It then follows YouTube's processing for half an hour, so the dashboard can say when
   the video is ready. Making it public is done by the operator in YouTube Studio.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx2
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Approval, Asset, Project, Upload
from accc.domain.actors import Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import (
    ApprovalAction,
    ApprovalStatus,
    AssetStatus,
    Audience,
    UploadStatus,
    YouTubeAccountStatus,
)
from accc.domain.publishing import (
    CATEGORIES,
    DAILY_UPLOADS,
    metadata_problems,
    video_resource,
    with_credits,
)
from accc.ids import new_id
from accc.schemas.publishing import UploadCreate, UploadOut
from accc.services import audit, editorial, storage
from accc.services.approvals import create_approval
from accc.services.assets import get_asset, is_finished_video
from accc.services.errors import Conflict, Forbidden, Invalid, NotFound, ServiceError
from accc.services.runtime import Runtime
from accc.services.tokens import TokenStoreError
from accc.services.youtube import YouTubeError, summarise_video, upload_video, video_state
from accc.services.youtube_accounts import AccessToken, account_for_channel, mark_reconnect_needed

log = logging.getLogger("accc.uploads")

#: A video may have one of these at a time; after a rejection, failure or cancel, another.
ACTIVE = frozenset(
    {
        UploadStatus.AWAITING_APPROVAL,
        UploadStatus.QUEUED,
        UploadStatus.UPLOADING,
        UploadStatus.UPLOADED,
    }
)
#: Seconds to wait before automatic tries 2 to 5 after a temporary failure.
RETRY_DELAYS = (60, 300, 900, 3600)
#: How long, and how often, the uploader follows YouTube's processing of a new upload.
FOLLOW_FOR = timedelta(minutes=30)
FOLLOW_EVERY = timedelta(seconds=30)
#: YouTube's upload states after which nothing changes by itself.
FINAL_STATES = frozenset({"processed", "failed", "rejected", "deleted"})
PROGRESS_EVERY_SECONDS = 1.0


class UploadStopped(Exception):
    """The server is shutting down; the upload goes back to the queue."""


# -- reading ---------------------------------------------------------------------------


def get_upload(session: Session, upload_id: str) -> Upload:
    upload = session.get(Upload, upload_id)
    if upload is None:
        raise NotFound(f"upload '{upload_id}' not found")
    return upload


def list_uploads(
    session: Session,
    *,
    project_id: str | None = None,
    asset_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[Upload]:
    query = select(Upload).order_by(Upload.created_at.desc(), Upload.id.desc()).limit(limit)
    if project_id:
        query = query.where(Upload.project_id == project_id)
    if asset_id:
        query = query.where(Upload.asset_id == asset_id)
    if status:
        query = query.where(Upload.status == status)
    return list(session.scalars(query))


def upload_out(upload: Upload) -> UploadOut:
    return UploadOut.model_validate(upload)


# -- preparing and deciding ------------------------------------------------------------


def prepare(session: Session, actor: Actor, data: UploadCreate) -> Upload:
    """Prepare a private upload of an approved video; it waits for the operator's approval."""
    asset = get_asset(session, data.asset_id)
    if not is_finished_video(asset):
        raise Invalid("only a finished video can be uploaded to YouTube", code="not_a_video")
    if asset.status != AssetStatus.APPROVED:
        raise Conflict(
            f"only a video the operator approved can be uploaded; this one is {asset.status}",
            code="video_not_approved",
        )
    review = editorial.checklist(session, asset.id)
    if not review.complete or review.synthetic_media is None:
        raise Conflict(
            "the video's editorial checklist is not complete: " + "; ".join(review.missing),
            code="checklist_incomplete",
        )
    project = asset_project(session, asset)
    channel = project.channel
    if project.archived_at is not None or channel.archived_at is not None:
        raise Invalid("the project or its channel is archived")
    account = account_for_channel(session, channel.id)
    if account is None:
        raise Conflict(
            f"connect the channel '{channel.name}' to YouTube first (Channels page)",
            code="youtube_not_connected",
        )
    if account.status != YouTubeAccountStatus.CONNECTED:
        raise Conflict(
            f"the channel's YouTube connection needs renewing: {account.status_message}",
            code="reconnect_needed",
        )
    active = session.scalar(
        select(Upload).where(Upload.asset_id == asset.id, Upload.status.in_(ACTIVE))
    )
    if active is not None:
        raise Conflict(
            f"this video already has an upload ({active.status}): {active.id}",
            code="already_uploading",
            upload_id=active.id,
        )
    tags = _tags(data.tags)
    description = with_credits(data.description, editorial.music_credits(session, asset))
    problems = metadata_problems(data.title, description, tags, data.category_id)
    if problems:
        raise Invalid("; ".join(problems), code="invalid_metadata", problems=problems)
    upload = Upload(
        id=new_id("upl"),
        project_id=project.id,
        channel_id=channel.id,
        asset_id=asset.id,
        status=UploadStatus.AWAITING_APPROVAL,
        title=data.title,
        description=description,
        tags=tags,
        category_id=data.category_id,
        language=channel.language,
        made_for_kids=channel.audience == Audience.MADE_FOR_KIDS,
        synthetic_media=bool(review.synthetic_media),
        privacy="private",
        youtube_channel_id=account.youtube_channel_id,
        youtube_title=account.youtube_title,
        size_bytes=asset.size_bytes,
        created_by=actor.label,
    )
    session.add(upload)
    approval = create_approval(
        session,
        action=ApprovalAction.UPLOAD_PRIVATE,
        subject_type="upload",
        subject_id=upload.id,
        project_id=project.id,
        title=f"Upload privately to YouTube: {data.title}",
        summary=(
            f"Uploads the video to {account.youtube_title or 'your YouTube channel'} as a "
            "private video. Nobody else can see it until you make it public in YouTube Studio."
        ),
        details={
            "upload_id": upload.id,
            "asset_id": asset.id,
            "video": asset.filename,
            "media_type": asset.media_type,
            "size_bytes": asset.size_bytes,
            "youtube_channel": account.youtube_title,
            "youtube_channel_id": account.youtube_channel_id,
            "title": upload.title,
            "description": upload.description,
            "tags": tags,
            "category": f"{data.category_id} {CATEGORIES[data.category_id]}",
            "privacy": "private",
            "made_for_kids": upload.made_for_kids,
            "synthetic_media": upload.synthetic_media,
            "language": upload.language,
        },
        requested_by=actor.label,
    )
    upload.approval_id = approval.id
    audit.record(
        session,
        actor,
        "upload.prepared",
        "upload",
        upload.id,
        {"asset_id": asset.id, "approval_id": approval.id, "title": upload.title},
    )
    session.flush()
    return upload


def asset_project(session: Session, asset: Asset) -> Project:
    project = session.get(Project, asset.project_id)
    if project is None:
        raise NotFound("the video's project no longer exists")
    return project


def decide_upload(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    """The ``upload_private`` decision: queue the upload, or record the refusal."""
    upload = session.get(Upload, approval.subject_id)
    if upload is None or upload.status != UploadStatus.AWAITING_APPROVAL:
        status = upload.status if upload else "missing"
        raise Conflict(f"the upload is not awaiting approval (status: {status})")
    if not approved:
        upload.status = UploadStatus.REJECTED
        upload.finished_at = timeutil.utcnow()
        return
    problem = _problem(session, upload)
    if problem is not None:
        raise Conflict(problem[1], code=problem[0])
    upload.status = UploadStatus.QUEUED
    upload.next_attempt_at = None


def retry(session: Session, actor: Actor, upload_id: str) -> Upload:
    """The operator tries a failed upload again (the approval still stands)."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator retries uploads", code="operator_only")
    upload = get_upload(session, upload_id)
    if upload.status != UploadStatus.FAILED:
        raise Conflict(f"only a failed upload can be retried (this one is {upload.status})")
    problem = _problem(session, upload)
    if problem is not None:
        raise Conflict(problem[1], code=problem[0])
    upload.status = UploadStatus.QUEUED
    upload.attempts = 0
    upload.next_attempt_at = None
    upload.finished_at = None
    upload.error_code = None
    upload.error_message = None
    audit.record(session, actor, "upload.retried", "upload", upload.id)
    session.flush()
    return upload


def cancel(session: Session, actor: Actor, upload_id: str) -> Upload:
    """The operator cancels an upload that has not started (or that failed)."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator cancels uploads", code="operator_only")
    upload = get_upload(session, upload_id)
    if upload.status == UploadStatus.UPLOADING:
        raise Conflict("the upload is running; wait for it to finish or fail")
    if upload.status == UploadStatus.UPLOADED:
        raise Conflict(
            "the video is already on YouTube (private); delete it in YouTube Studio if you "
            "do not want it"
        )
    if upload.status not in (
        UploadStatus.AWAITING_APPROVAL,
        UploadStatus.QUEUED,
        UploadStatus.FAILED,
    ):
        raise Conflict(f"the upload is already {upload.status}")
    if upload.approval_id:
        approval = session.get(Approval, upload.approval_id)
        if approval is not None and approval.status == ApprovalStatus.PENDING:
            approval.status = ApprovalStatus.CANCELLED
            approval.decided_by = actor.label
            approval.decided_at = timeutil.utcnow()
            approval.decision_note = "upload was cancelled"
    upload.status = UploadStatus.CANCELLED
    upload.finished_at = timeutil.utcnow()
    audit.record(session, actor, "upload.cancelled", "upload", upload.id)
    session.flush()
    return upload


def _tags(tags: list[str]) -> list[str]:
    """Tags without repeats (ignoring case), in the order given."""
    seen: set[str] = set()
    kept = []
    for tag in (t.strip() for t in tags):
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            kept.append(tag)
    return kept


def _problem(session: Session, upload: Upload) -> tuple[str, str] | None:
    """Why this upload cannot go ahead now, as (code, message); None if it can."""
    asset = session.get(Asset, upload.asset_id)
    if asset is None or asset.status != AssetStatus.APPROVED:
        return "video_not_approved", "the video is no longer approved"
    account = account_for_channel(session, upload.channel_id)
    if account is None:
        return (
            "youtube_not_connected",
            "the channel is no longer connected to YouTube; connect it, then retry",
        )
    if account.youtube_channel_id != upload.youtube_channel_id:
        return (
            "youtube_changed",
            "the channel is now connected to a different YouTube channel than the one this "
            "upload was prepared for; prepare the upload again",
        )
    if account.status != YouTubeAccountStatus.CONNECTED:
        return "reconnect_needed", "connect the channel to YouTube again, then retry"
    return None


# -- the uploader ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    """What one upload run needs, copied out of the database before the network starts."""

    upload_id: str
    channel_id: str
    attempt: int
    path: Path
    sha256: str
    media_type: str
    size: int
    resource: dict[str, Any]


def recover_interrupted(runtime: Runtime) -> int:
    """Uploads cut off by a stop or a crash go back to the queue; they start again."""
    with runtime.db.write() as session:
        stuck = list(session.scalars(select(Upload).where(Upload.status == UploadStatus.UPLOADING)))
        for upload in stuck:
            upload.status = UploadStatus.QUEUED
            upload.next_attempt_at = None
            upload.bytes_sent = 0
            upload.error_message = "the command centre stopped during the upload; it starts again"
            audit.record(session, "system", "upload.requeued", "upload", upload.id)
    return len(stuck)


def run_due(runtime: Runtime) -> bool:
    """Upload the next queued video whose time has come. Returns whether one ran."""
    plan = _claim_next(runtime)
    if plan is None:
        return False
    try:
        video = _send(runtime, plan)
    except UploadStopped:
        _requeue(runtime, plan.upload_id)
    except YouTubeError as error:
        _failed(runtime, plan, error)
    except TokenStoreError as error:
        _failed(runtime, plan, YouTubeError(str(error), code="no_credential_store"))
    except ServiceError as error:  # for example, the OAuth client was removed from .env
        _failed(runtime, plan, YouTubeError(error.message, code=error.code))
    except (httpx2.HTTPError, OSError) as error:
        message = f"the connection to YouTube failed: {type(error).__name__}"
        _failed(runtime, plan, YouTubeError(message, code="unavailable", retryable=True))
    else:
        _finished(runtime, plan, video)
    return True


def _claim_next(runtime: Runtime) -> _Plan | None:
    now = timeutil.utcnow()
    with runtime.db.write() as session:
        upload = session.scalar(
            select(Upload)
            .where(
                Upload.status == UploadStatus.QUEUED,
                or_(Upload.next_attempt_at.is_(None), Upload.next_attempt_at <= now),
            )
            .order_by(Upload.created_at, Upload.id)
            .limit(1)
        )
        if upload is None:
            return None
        started = session.scalar(
            select(func.count())
            .select_from(Upload)
            .where(Upload.started_at >= now - timedelta(days=1), Upload.id != upload.id)
        )
        if (started or 0) >= DAILY_UPLOADS:
            upload.next_attempt_at = now + timedelta(hours=1)
            upload.error_message = (
                f"waiting: {DAILY_UPLOADS} uploads in 24 hours is YouTube's default daily limit"
            )
            return None
        problem = _problem(session, upload)
        if problem is not None:
            upload.status = UploadStatus.FAILED
            upload.finished_at = now
            upload.error_code, upload.error_message = problem
            audit.record(
                session, "system", "upload.failed", "upload", upload.id, {"code": problem[0]}
            )
            return None
        asset = get_asset(session, upload.asset_id)
        upload.status = UploadStatus.UPLOADING
        upload.attempts += 1
        upload.started_at = now
        upload.bytes_sent = 0
        upload.next_attempt_at = None
        upload.error_code = None
        upload.error_message = None
        audit.record(
            session, "system", "upload.started", "upload", upload.id, {"attempt": upload.attempts}
        )
        return _Plan(
            upload_id=upload.id,
            channel_id=upload.channel_id,
            attempt=upload.attempts,
            path=storage.resolve_media(runtime.settings, asset.stored_path),
            sha256=asset.sha256,
            media_type=asset.media_type,
            size=asset.size_bytes,
            resource=video_resource(
                title=upload.title,
                description=upload.description,
                tags=upload.tags,
                category_id=upload.category_id,
                made_for_kids=upload.made_for_kids,
                synthetic_media=upload.synthetic_media,
                language=upload.language,
            ),
        )


def _send(runtime: Runtime, plan: _Plan) -> dict[str, Any]:
    if not plan.path.is_file():
        raise YouTubeError("the video file is missing from the data folder", code="file_missing")
    if storage.sha256_file(plan.path) != plan.sha256:
        raise YouTubeError(
            "the video file is not the one the operator approved: it changed on disk",
            code="file_changed",
        )

    def pause(seconds: float) -> None:
        if runtime.stopping.wait(seconds * runtime.google.backoff_scale):
            raise UploadStopped

    with runtime.google.client() as http:
        return upload_video(
            http,
            runtime.google.endpoints,
            AccessToken(runtime, plan.channel_id, http),
            plan.resource,
            plan.path,
            plan.media_type,
            on_progress=_Progress(runtime, plan.upload_id),
            sleep=pause,
        )


class _Progress:
    """Records how much has been sent (at most once a second) and stops on shutdown."""

    def __init__(self, runtime: Runtime, upload_id: str) -> None:
        self._runtime = runtime
        self._upload_id = upload_id
        self._last = 0.0

    def __call__(self, sent: int) -> None:
        if self._runtime.stopping.is_set():
            raise UploadStopped
        now = time.monotonic()
        if now - self._last < PROGRESS_EVERY_SECONDS:
            return
        self._last = now
        with self._runtime.db.write() as session:
            upload = session.get(Upload, self._upload_id)
            if upload is not None:
                upload.bytes_sent = sent


def _requeue(runtime: Runtime, upload_id: str) -> None:
    with runtime.db.write() as session:
        upload = session.get(Upload, upload_id)
        if upload is not None and upload.status == UploadStatus.UPLOADING:
            upload.status = UploadStatus.QUEUED
            upload.bytes_sent = 0
            upload.error_message = "the command centre stopped during the upload; it starts again"


def _failed(runtime: Runtime, plan: _Plan, error: YouTubeError) -> None:
    now = timeutil.utcnow()
    temporary = error.retryable or error.code == "session_expired"
    again = temporary and plan.attempt <= len(RETRY_DELAYS)
    if error.code == "reconnect_needed":
        mark_reconnect_needed(runtime, plan.channel_id, error.message)
    with runtime.db.write() as session:
        upload = session.get(Upload, plan.upload_id)
        if upload is None:
            return
        upload.error_code = error.code
        if again:
            delay = RETRY_DELAYS[plan.attempt - 1]
            upload.status = UploadStatus.QUEUED
            upload.next_attempt_at = now + timedelta(seconds=delay)
            upload.error_message = f"{error.message} (trying again in {_wait_words(delay)})"
        else:
            upload.status = UploadStatus.FAILED
            upload.finished_at = now
            upload.error_message = error.message
        audit.record(
            session,
            "system",
            "upload.retry_scheduled" if again else "upload.failed",
            "upload",
            upload.id,
            {"code": error.code, "message": error.message[:500], "attempt": plan.attempt},
        )
    log.warning("upload %s attempt %d: %s", plan.upload_id, plan.attempt, error.message)


def _finished(runtime: Runtime, plan: _Plan, video: dict[str, Any]) -> None:
    now = timeutil.utcnow()
    state = summarise_video(video)
    video_id = str(video.get("id") or "")[:32]
    with runtime.db.write() as session:
        upload = session.get(Upload, plan.upload_id)
        if upload is None:
            return
        upload.status = UploadStatus.UPLOADED
        upload.finished_at = now
        upload.bytes_sent = plan.size
        upload.youtube_video_id = video_id or None
        upload.youtube_state = state
        upload.checked_at = now
        if not video_id:
            upload.error_code = "no_video_id"
            upload.error_message = (
                "YouTube did not say which video it created; look in YouTube Studio"
            )
        elif state.get("privacyStatus", "private") != "private":
            upload.error_code = "not_private"
            upload.error_message = (
                f"YouTube reports the video as {state['privacyStatus']}, not private: "
                "check it in YouTube Studio now"
            )
        account = account_for_channel(session, plan.channel_id)
        if account is not None:
            account.last_used_at = now
        audit.record(
            session,
            "system",
            "upload.finished",
            "upload",
            upload.id,
            {"youtube_video_id": video_id, "privacy": state.get("privacyStatus")},
        )
    log.info("upload %s is on YouTube as private video %s", plan.upload_id, video_id)


def _wait_words(seconds: int) -> str:
    return f"{seconds // 60} minute{'s' if seconds >= 120 else ''}" if seconds < 3600 else "an hour"


# -- following YouTube's processing ------------------------------------------------------------


def follow_due(runtime: Runtime) -> int:
    """Ask YouTube how recent uploads are processing. Returns how many were checked."""
    now = timeutil.utcnow()
    with runtime.db.read() as session:
        recent = session.scalars(
            select(Upload).where(
                Upload.status == UploadStatus.UPLOADED, Upload.finished_at >= now - FOLLOW_FOR
            )
        )
        due = [
            upload.id
            for upload in recent
            if upload.youtube_video_id
            and (upload.youtube_state or {}).get("uploadStatus") not in FINAL_STATES
            and (upload.checked_at is None or upload.checked_at <= now - FOLLOW_EVERY)
        ]
    for upload_id in due:
        try:
            check(runtime, upload_id)
        except ServiceError as error:
            log.info("could not check upload %s on YouTube: %s", upload_id, error.message)
    return len(due)


def check(runtime: Runtime, upload_id: str) -> Upload:
    """Ask YouTube where an uploaded video is (processing, ready, rejected...)."""
    with runtime.db.read() as session:
        upload = get_upload(session, upload_id)
        if upload.status != UploadStatus.UPLOADED or not upload.youtube_video_id:
            raise Conflict("only an uploaded video can be checked on YouTube", code="not_uploaded")
        channel_id, video_id = upload.channel_id, upload.youtube_video_id
    try:
        with runtime.google.client() as http:
            token = AccessToken(runtime, channel_id, http)
            state = video_state(http, runtime.google.endpoints, token(), video_id)
    except YouTubeError as error:
        if error.code == "reconnect_needed":
            mark_reconnect_needed(runtime, channel_id, error.message)
        raise Conflict(error.message, code=error.code) from None
    except TokenStoreError as error:
        raise Conflict(str(error), code="no_credential_store") from None
    except httpx2.HTTPError as error:
        raise Conflict(
            f"YouTube could not be reached: {type(error).__name__}", code="unavailable"
        ) from None
    with runtime.db.write() as session:
        upload = get_upload(session, upload_id)
        upload.youtube_state = state
        upload.checked_at = timeutil.utcnow()
        session.flush()
        return upload
