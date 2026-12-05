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
    CHARACTER = "character"  # where a character's pose sheets are drawn (Milestone 5)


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
    APPROVE_SCRIPT = "approve_script"
    APPROVE_STORYBOARD = "approve_storyboard"
    APPROVE_CHARACTER = "approve_character"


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


# -- production pipeline (Milestone 4) ------------------------------------------------


class RequestKind(StrEnum):
    REQUEST = "request"  # the operator asks for something
    PITCH = "pitch"  # the agent proposes something; the operator accepts or declines


class RequestStatus(StrEnum):
    PROPOSED = "proposed"  # a pitch waiting for the operator
    OPEN = "open"  # ready to be worked on
    IN_PROGRESS = "in_progress"  # a project was started for it
    DONE = "done"  # its video was approved
    DECLINED = "declined"


class DraftStatus(StrEnum):
    """Status of one script or storyboard version."""

    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"  # a newer version was written before this one was decided


class ProductionStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"  # a newer production replaced it


class ImageSource(StrEnum):
    SDXL = "sdxl"  # image.sdxl-scenes on Kaggle (Milestone 3)
    PLACEHOLDER = "placeholder"  # mock.placeholder-image, for trying the pipeline


class CheckSeverity(StrEnum):
    NOTICE = "notice"
    WARNING = "warning"


class LibraryKind(StrEnum):
    MUSIC = "music"


class LibraryStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"  # kept for the record; no longer offered for new videos


# -- publishing (Milestone 6) ---------------------------------------------------------


class YouTubeAccountStatus(StrEnum):
    CONNECTED = "connected"
    RECONNECT_NEEDED = "reconnect_needed"  # Google refused the sign-in; connect again


class UploadStatus(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"  # approved; starts at the next free moment (or at next_attempt_at)
    UPLOADING = "uploading"
    UPLOADED = "uploaded"  # on YouTube as a private video
    FAILED = "failed"  # gave up; the message says why, and the operator may retry
    REJECTED = "rejected"  # the operator said no
    CANCELLED = "cancelled"


# -- characters (Milestone 5) -----------------------------------------------------------


class CharacterStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"  # kept for the record and old episodes; not offered for new ones
