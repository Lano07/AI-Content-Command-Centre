"""Database tables.

Conventions
- Primary keys are readable prefixed ULIDs (``job_01J...``), see ``accc.ids``.
  Registry rows (providers, models, workflows) use their natural keys instead.
- Enum-like columns are plain strings validated in Python (``accc.domain.enums``),
  so adding a value never needs a table rebuild in SQLite.
- Times are timezone-aware UTC (``UTCDateTime``).
- JSON columns are replaced, never mutated in place, so changes are detected.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from accc import timeutil
from accc.database.base import Base


def _now() -> datetime:
    # Indirection so tests can move the clock by patching accc.timeutil.utcnow.
    return timeutil.utcnow()


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


# -- channels and projects ------------------------------------------------------


class Channel(TimestampMixin, Base):
    __tablename__ = "channels"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    audience: Mapped[str] = mapped_column(String(32), default="general")
    # Monetised channels may only use models whose licence allows commercial use.
    monetised: Mapped[bool] = mapped_column(default=False)
    language: Mapped[str] = mapped_column(String(16), default="en")
    description: Mapped[str] = mapped_column(Text, default="")
    profile: Mapped[dict[str, Any]] = mapped_column(default=dict)
    archived_at: Mapped[datetime | None] = mapped_column(default=None)

    projects: Mapped[list[Project]] = relationship(back_populates="channel")


class Project(TimestampMixin, Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    format: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="draft")
    brief: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(80))
    archived_at: Mapped[datetime | None] = mapped_column(default=None)

    channel: Mapped[Channel] = relationship(back_populates="projects")


# -- registries (synchronised from config/ and workflows/) -------------------------


class Provider(TimestampMixin, Base):
    """Where jobs run. Facts come from config/providers.toml; `enabled` is the operator's switch."""

    __tablename__ = "providers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    execution: Mapped[str] = mapped_column(String(16))
    transport: Mapped[str] = mapped_column(String(32))
    cost_class: Mapped[str] = mapped_column(String(16))
    integration_status: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(default=False)
    capabilities: Mapped[list[str]] = mapped_column(default=list)
    source: Mapped[str] = mapped_column(Text, default="")
    terms_url: Mapped[str] = mapped_column(Text, default="")
    verified_on: Mapped[date | None] = mapped_column(default=None)
    quota_notes: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    # sha256 of the policy-relevant facts; when it changes the provider is disabled for review.
    facts_checksum: Mapped[str] = mapped_column(String(64), default="")
    in_config: Mapped[bool] = mapped_column(default=True)


class ModelRecord(TimestampMixin, Base):
    """An AI model, with its code and weight licences checked separately."""

    __tablename__ = "models"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    capability: Mapped[str] = mapped_column(String(32))
    code_licence: Mapped[str] = mapped_column(String(120), default="")
    weights_licence: Mapped[str] = mapped_column(String(120), default="")
    commercial_use: Mapped[str] = mapped_column(String(32), default="unknown")
    licence_url: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    verified_on: Mapped[date | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    in_config: Mapped[bool] = mapped_column(default=True)


class Workflow(Base):
    """An immutable, versioned recipe a worker can run (id ``<key>@<version>``)."""

    __tablename__ = "workflows"
    __table_args__ = (UniqueConstraint("key", "version"),)

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    key: Mapped[str] = mapped_column(String(80))
    version: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    engine: Mapped[str] = mapped_column(String(32))
    capability: Mapped[str] = mapped_column(String(32))
    model_id: Mapped[str | None] = mapped_column(ForeignKey("models.id"), default=None)
    providers: Mapped[list[str]] = mapped_column(default=list)
    parameters_schema: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Input rules: which approved files a job may take, per role (empty for most workflows).
    inputs: Mapped[list[Any]] = mapped_column(default=list, server_default=text("'[]'"))
    outputs: Mapped[list[Any]] = mapped_column(default=list)
    limits: Mapped[dict[str, Any]] = mapped_column(default=dict)
    engine_config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    checksum: Mapped[str] = mapped_column(String(64))
    source_path: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(default=_now)

    model: Mapped[ModelRecord | None] = relationship()


# -- jobs ------------------------------------------------------------------------


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_queue", "status", "priority", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"))
    provider_id: Mapped[str] = mapped_column(ForeignKey("providers.id"))
    capability: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(32), default="draft")
    priority: Mapped[int] = mapped_column(default=0)
    parameters: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Input files, in order: [{"role": "images", "asset_id": "ast_..."}, ...]
    inputs: Mapped[list[Any]] = mapped_column(default=list, server_default=text("'[]'"))
    attempt: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    requested_by: Mapped[str] = mapped_column(String(80))
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"), default=None)
    policy_reasons: Mapped[list[Any]] = mapped_column(default=list)
    policy_warnings: Mapped[list[Any]] = mapped_column(default=list)

    # Lease: which worker holds the job, until when. Only a hash of the token is stored.
    worker_id: Mapped[str | None] = mapped_column(String(64), default=None)
    lease_token_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    lease_expires_at: Mapped[datetime | None] = mapped_column(default=None)
    claimed_at: Mapped[datetime | None] = mapped_column(default=None)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    heartbeat_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
    progress: Mapped[float] = mapped_column(default=0.0)
    progress_message: Mapped[str] = mapped_column(String(200), default="")

    cancel_requested: Mapped[bool] = mapped_column(default=False)
    cancel_reason: Mapped[str] = mapped_column(Text, default="")
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    log_tail: Mapped[str] = mapped_column(Text, default="")

    project: Mapped[Project] = relationship()
    workflow: Mapped[Workflow] = relationship()
    provider: Mapped[Provider] = relationship()
    events: Mapped[list[JobEvent]] = relationship(
        back_populates="job", order_by="JobEvent.id", cascade="all, delete-orphan"
    )


class JobEvent(Base):
    """One row per job state change: the job's complete, append-only history."""

    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    at: Mapped[datetime] = mapped_column(default=_now)
    from_status: Mapped[str | None] = mapped_column(String(32), default=None)
    to_status: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)

    job: Mapped[Job] = relationship(back_populates="events")


# -- approvals, assets, audit -----------------------------------------------------


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    action: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(96), index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id"), default=None, index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
    requested_by: Mapped[str] = mapped_column(String(80))
    requested_at: Mapped[datetime] = mapped_column(default=_now)
    decided_by: Mapped[str | None] = mapped_column(String(80), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    decision_note: Mapped[str] = mapped_column(Text, default="")


class Asset(Base):
    """A file produced by a job (or imported), stored under the data folder."""

    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), default=None, index=True)
    kind: Mapped[str] = mapped_column(String(16))
    role: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="pending_review")
    filename: Mapped[str] = mapped_column(String(128))
    # Relative to the media folder, with forward slashes (portable between Windows and Linux).
    stored_path: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)


class AuditEvent(Base):
    """Append-only record of decisions and configuration changes."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(default=_now, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(64))
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(96), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)


class WorkerRecord(Base):
    """Workers seen by the command centre (updated on claim and heartbeat)."""

    __tablename__ = "workers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    providers: Mapped[list[str]] = mapped_column(default=list)
    engines: Mapped[list[str]] = mapped_column(default=list)
    protocol: Mapped[str] = mapped_column(String(32), default="")
    first_seen_at: Mapped[datetime] = mapped_column(default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(default=_now)
    current_job_id: Mapped[str | None] = mapped_column(String(40), default=None)


# -- production pipeline (Milestone 4) --------------------------------------------


class StudioRequest(TimestampMixin, Base):
    """The AI Studio inbox: something to make, asked by the operator or pitched by the agent."""

    __tablename__ = "requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(200))
    brief: Mapped[str] = mapped_column(Text, default="")
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id"), default=None, index=True
    )
    created_by: Mapped[str] = mapped_column(String(80))
    decided_by: Mapped[str | None] = mapped_column(String(80), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    decision_note: Mapped[str] = mapped_column(Text, default="")

    channel: Mapped[Channel] = relationship()


class Source(Base):
    """A research source: where a fact in a script comes from."""

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300))
    publisher: Mapped[str] = mapped_column(String(200), default="")
    accessed_on: Mapped[date]
    excerpt: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Script(Base):
    """One version of a project's narration script. A version never changes once written."""

    __tablename__ = "scripts"
    __table_args__ = (UniqueConstraint("project_id", "version"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text, default="")
    # [{"text": "...", "source_ids": ["src_..."]}]: the facts the script states, and their sources.
    claims: Mapped[list[Any]] = mapped_column(default=list)
    word_count: Mapped[int]
    estimated_seconds: Mapped[float]
    # Originality and length findings, computed when the version is written.
    checks: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(24), index=True)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"), default=None)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)


class Storyboard(Base):
    """One version of a project's storyboard: the approved script split into scenes."""

    __tablename__ = "storyboards"
    __table_args__ = (UniqueConstraint("project_id", "version"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    script_id: Mapped[str] = mapped_column(ForeignKey("scripts.id"))
    version: Mapped[int]
    style: Mapped[str] = mapped_column(Text, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, default="")
    # [{"narration": "...", "visual": "...", "notes": "..."}], in order.
    scenes: Mapped[list[Any]] = mapped_column(default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    checks: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(24), index=True)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"), default=None)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)


class Production(TimestampMixin, Base):
    """A run that turns an approved storyboard into narration, scene images and a video."""

    __tablename__ = "productions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    storyboard_id: Mapped[str] = mapped_column(ForeignKey("storyboards.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    image_source: Mapped[str] = mapped_column(String(16))
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    narration_job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), default=None)
    image_job_ids: Mapped[list[Any]] = mapped_column(default=list)
    render_job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), default=None)
    created_by: Mapped[str] = mapped_column(String(80))


class EditorialReview(TimestampMixin, Base):
    """The editorial checklist of one finished video, and the quality reviewer's report."""

    __tablename__ = "editorial_reviews"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), unique=True)
    # {"facts_checked": {"checked": true, "by": "operator", "at": "..."}, ...}
    answers: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Does the video need YouTube's altered or synthetic content label? Decided by the operator.
    synthetic_media: Mapped[bool | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    report: Mapped[dict[str, Any]] = mapped_column(default=dict)


class LibraryItem(TimestampMixin, Base):
    """Reusable creative material (music, for now) with the licence it was obtained under."""

    __tablename__ = "library_items"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(128))
    # Relative to the media folder, with forward slashes.
    stored_path: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    licence: Mapped[str] = mapped_column(String(120))
    commercial_use: Mapped[str] = mapped_column(String(32))
    # Credit line the licence asks for; it goes into the video description when published.
    attribution: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200), default="")
    verified_on: Mapped[date | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[str] = mapped_column(String(80))


# -- publishing (Milestone 6) -------------------------------------------------------------


class YouTubeAccount(TimestampMixin, Base):
    """A command-centre channel's connection to a YouTube channel (ADR-031).

    The refresh token is not here (ADR-032): it lives in the operator's system credential store
    (Windows Credential Manager), under ``accc.services.tokens.token_key(channel_id)``.
    """

    __tablename__ = "youtube_accounts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id"), unique=True)
    youtube_channel_id: Mapped[str] = mapped_column(String(64))
    youtube_title: Mapped[str] = mapped_column(String(200), default="")
    youtube_handle: Mapped[str] = mapped_column(String(200), default="")
    scopes: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(24), default="connected")
    status_message: Mapped[str] = mapped_column(Text, default="")
    connected_by: Mapped[str] = mapped_column(String(80))
    connected_at: Mapped[datetime] = mapped_column(default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(default=None)


class Upload(TimestampMixin, Base):
    """One video's private upload to YouTube: its details, the approval and the progress."""

    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id"), index=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list[Any]] = mapped_column(default=list)
    category_id: Mapped[int] = mapped_column(default=24)
    language: Mapped[str] = mapped_column(String(16), default="en")
    # From the channel's audience and the editorial checklist, when the upload was prepared.
    made_for_kids: Mapped[bool] = mapped_column(default=False)
    synthetic_media: Mapped[bool] = mapped_column(default=True)
    # Always "private" (ADR-031); kept so the record says what was sent.
    privacy: Mapped[str] = mapped_column(String(16), default="private")
    youtube_channel_id: Mapped[str] = mapped_column(String(64))
    youtube_title: Mapped[str] = mapped_column(String(200), default="")
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"), default=None)
    size_bytes: Mapped[int] = mapped_column(default=0)
    bytes_sent: Mapped[int] = mapped_column(default=0)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(default=None)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
    youtube_video_id: Mapped[str | None] = mapped_column(String(32), default=None)
    # What YouTube last said about the video: uploadStatus, privacyStatus, processingStatus...
    youtube_state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    checked_at: Mapped[datetime | None] = mapped_column(default=None)
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    created_by: Mapped[str] = mapped_column(String(80))


# -- characters (Milestone 5) ----------------------------------------------------------------


class Character(TimestampMixin, Base):
    """A recurring character of a channel. Its look, voice and poses live in its versions."""

    __tablename__ = "characters"
    __table_args__ = (UniqueConstraint("channel_id", "slug"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(64))
    # Where the character's pose sheets are drawn: a project of format "character".
    design_project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[str] = mapped_column(String(80))


class CharacterVersion(Base):
    """One version of a character. A version never changes once written (ADR-034)."""

    __tablename__ = "character_versions"
    __table_args__ = (UniqueConstraint("character_id", "version"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id"), index=True)
    version: Mapped[int]
    # What the character looks like, in words an image model can draw.
    description: Mapped[str] = mapped_column(Text)
    personality: Mapped[str] = mapped_column(Text, default="")
    # [{"name": "sunny orange", "hex": "#FFA500"}]
    palette: Mapped[list[Any]] = mapped_column(default=list)
    # {"voice": "af_bella", "speed": 1.0}
    voice: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # [{"character_id": "chr_...", "relation": "best friend"}]
    relationships: Mapped[list[Any]] = mapped_column(default=list)
    # [{"name": "waving", "asset_id": "ast_..."}]: approved cut-outs from the design project.
    poses: Mapped[list[Any]] = mapped_column(default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    checks: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(24), index=True)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"), default=None)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
