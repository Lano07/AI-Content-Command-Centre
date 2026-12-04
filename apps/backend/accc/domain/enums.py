"""Vocabulary shared by the whole control plane.

Values are stored as plain strings in the database, so adding a value later
needs no schema change - but removing or renaming one does.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OPERATOR = "operator"  # the human, through the dashboard
    AGENT = "agent"  # Claude Code, through the CLI/API
    WORKER = "worker"  # compute workers
    SYSTEM = "system"  # internal transitions (lease expiry, automatic retry)


class ChannelKind(StrEnum):
    ENTERTAINMENT = "entertainment"
    KIDS = "kids"
    CLIPS = "clips"
    OTHER = "other"


class Audience(StrEnum):
    GENERAL = "general"
    MADE_FOR_KIDS = "made_for_kids"


class ProjectFormat(StrEnum):
    SHORT = "short"
    EPISODE = "episode"
    CLIP = "clip"
    OTHER = "other"


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    IN_PRODUCTION = "in_production"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"


class CostClass(StrEnum):
    FREE = "free"
    TRIAL = "trial"
    PAID = "paid"
    UNKNOWN = "unknown"


class IntegrationStatus(StrEnum):
    AVAILABLE = "available"  # an adapter/worker exists and can run jobs
    PLANNED = "planned"  # researched, not integrated yet
    EXCLUDED = "excluded"  # deliberately not used (e.g. paid)


class ProviderKind(StrEnum):
    MOCK = "mock"
    LOCAL = "local"
    CLOUD_NOTEBOOK = "cloud_notebook"
    HOSTED_SPACE = "hosted_space"
    HOSTED_API = "hosted_api"


class Execution(StrEnum):
    LOCAL = "local"
    REMOTE = "remote"


class TransportKind(StrEnum):
    HTTP_PULL = "http_pull"
    FOLDER = "folder"
    KAGGLE_API = "kaggle_api"
    NONE = "none"


class Capability(StrEnum):
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    TEXT = "text"
    EDITING = "editing"
    TRANSCRIPTION = "transcription"


class CommercialUse(StrEnum):
    ALLOWED = "allowed"  # permissive licence (conditions, if any, documented in notes)
    CONDITIONAL = "conditional"  # commercial use only under thresholds/conditions - review needed
    NON_COMMERCIAL = "non_commercial"  # not allowed for commercial use
    UNKNOWN = "unknown"  # not reviewed yet


class WorkflowStatus(StrEnum):
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    BLOCKED = "blocked"


class JobStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"
    WAITING_FOR_PROVIDER = "waiting_for_provider"
    CLAIMED = "claimed"
    RUNNING = "running"
    UPLOADING_RESULT = "uploading_result"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED_BY_POLICY = "blocked_by_policy"


class ApprovalAction(StrEnum):
    RUN_GENERATION = "run_generation"
    ACCEPT_RESULT = "accept_result"
    DELETE_PROJECT = "delete_project"
    DELETE_ASSET = "delete_asset"
    UPLOAD_PRIVATE = "upload_private"
    PUBLISH_PUBLIC = "publish_public"
    SCHEDULE_PUBLISH = "schedule_publish"
    CONNECT_ACCOUNT = "connect_account"
    ENABLE_TRIAL_PROVIDER = "enable_trial_provider"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class AssetKind(StrEnum):
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    SUBTITLE = "subtitle"
    TEXT = "text"
    DATA = "data"


class AssetStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
