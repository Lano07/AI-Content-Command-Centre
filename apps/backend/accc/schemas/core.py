"""Channels, projects, jobs, approvals, assets and audit events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, computed_field, field_validator

from accc.domain.enums import (
    ApprovalAction,
    ApprovalStatus,
    AssetKind,
    AssetStatus,
    Audience,
    ChannelKind,
    JobStatus,
    ProjectFormat,
    ProjectStatus,
)
from accc.schemas.common import Out, Schema, limit_json_size
from accc.schemas.pipeline import (
    ProductionOut,
    RequestOut,
    ScriptOut,
    SourceOut,
    StoryboardOut,
)

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
LANGUAGE_PATTERN = r"^[a-z]{2,3}(?:-[A-Z]{2})?$"


# -- channels ----------------------------------------------------------------------


class ChannelCreate(Schema):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=64, pattern=SLUG_PATTERN)
    kind: ChannelKind = ChannelKind.ENTERTAINMENT
    audience: Audience = Audience.GENERAL
    monetised: bool = False
    language: str = Field(default="en", pattern=LANGUAGE_PATTERN)
    description: str = Field(default="", max_length=2000)
    profile: dict[str, Any] = Field(default_factory=dict)

    _profile_size = field_validator("profile")(limit_json_size)


class ChannelUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: ChannelKind | None = None
    audience: Audience | None = None
    monetised: bool | None = None
    language: str | None = Field(default=None, pattern=LANGUAGE_PATTERN)
    description: str | None = Field(default=None, max_length=2000)
    profile: dict[str, Any] | None = None
    archived: bool | None = None

    @field_validator("profile")
    @classmethod
    def _profile_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if value is None else limit_json_size(value)


class ChannelOut(Out):
    id: str
    slug: str
    name: str
    kind: ChannelKind
    audience: Audience
    monetised: bool
    language: str
    description: str
    profile: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


# -- projects ----------------------------------------------------------------------


class ProjectCreate(Schema):
    channel_id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    format: ProjectFormat = ProjectFormat.SHORT
    brief: str = Field(default="", max_length=10_000)


class ProjectUpdate(Schema):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    format: ProjectFormat | None = None
    status: ProjectStatus | None = None
    brief: str | None = Field(default=None, max_length=10_000)
    archived: bool | None = None


class ProjectOut(Out):
    id: str
    channel_id: str
    title: str
    format: ProjectFormat
    status: ProjectStatus
    brief: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


# -- jobs ------------------------------------------------------------------------------


class JobInputIn(Schema):
    role: str = Field(
        pattern=r"^[a-z][a-z0-9_]{0,63}$", description="An input role of the workflow"
    )
    asset_id: str = Field(
        min_length=1, max_length=40, description="An approved file of the project"
    )


class JobCreate(Schema):
    project_id: str = Field(min_length=1, max_length=40)
    workflow_id: str = Field(
        min_length=1,
        max_length=96,
        description="Workflow id ('key@version'), or a key to use its newest active version",
    )
    provider_id: str | None = Field(
        default=None, max_length=64, description="Defaults to the workflow's first provider"
    )
    parameters: dict[str, Any] = Field(default_factory=dict)
    title: str = Field(default="", max_length=200)
    priority: int = Field(default=0, ge=-10, le=10)
    inputs: list[JobInputIn] = Field(
        default_factory=list,
        max_length=50,
        description="Files from earlier jobs, in order (for example the scene images of a video)",
    )

    _parameters_size = field_validator("parameters")(limit_json_size)


class JobCancel(Schema):
    reason: str = Field(default="", max_length=500)


class PolicyReasonOut(Out):
    code: str
    message: str


class JobInputOut(Out):
    role: str
    asset_id: str


class JobOut(Out):
    id: str
    project_id: str
    workflow_id: str
    provider_id: str
    capability: str
    title: str
    status: JobStatus
    priority: int
    parameters: dict[str, Any]
    inputs: list[JobInputOut]
    attempt: int
    max_attempts: int
    requested_by: str
    approval_id: str | None
    policy_reasons: list[PolicyReasonOut]
    policy_warnings: list[PolicyReasonOut]
    worker_id: str | None
    lease_expires_at: datetime | None
    claimed_at: datetime | None
    started_at: datetime | None
    heartbeat_at: datetime | None
    finished_at: datetime | None
    progress: float
    progress_message: str
    cancel_requested: bool
    cancel_reason: str
    error_code: str | None
    error_message: str | None
    metrics: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class JobEventOut(Out):
    id: int
    at: datetime
    from_status: JobStatus | None
    to_status: JobStatus
    actor: str
    message: str
    data: dict[str, Any]


# -- assets ---------------------------------------------------------------------------


class AssetOut(Out):
    id: str
    project_id: str
    job_id: str | None
    kind: AssetKind
    role: str
    status: AssetStatus
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    metadata: dict[str, Any] = Field(validation_alias="meta")
    created_at: datetime
    decided_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def content_url(self) -> str:
        return f"/api/assets/{self.id}/content"


class JobDetailOut(JobOut):
    events: list[JobEventOut]
    assets: list[AssetOut]
    log_tail: str


# -- approvals ------------------------------------------------------------------------


class ApprovalDecision(Schema):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=2000)


class ApprovalOut(Out):
    id: str
    action: ApprovalAction
    status: ApprovalStatus
    subject_type: str
    subject_id: str
    project_id: str | None
    title: str
    summary: str
    details: dict[str, Any]
    requested_by: str
    requested_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str


class ProjectDetailOut(ProjectOut):
    channel: ChannelOut
    jobs: list[JobOut]
    assets: list[AssetOut]
    approvals: list[ApprovalOut]
    # The production pipeline (Milestone 4); versions newest first.
    requests: list[RequestOut]
    sources: list[SourceOut]
    scripts: list[ScriptOut]
    storyboards: list[StoryboardOut]
    productions: list[ProductionOut]


# -- audit ------------------------------------------------------------------------------


class AuditEventOut(Out):
    id: int
    at: datetime
    actor: str
    action: str
    subject_type: str
    subject_id: str
    details: dict[str, Any]
