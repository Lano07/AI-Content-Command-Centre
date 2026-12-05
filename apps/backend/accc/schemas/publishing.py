"""YouTube connections and private uploads (Milestone 6)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, computed_field

from accc.domain.enums import UploadStatus, YouTubeAccountStatus
from accc.domain.publishing import DEFAULT_CATEGORY, TITLE_MAX_CHARS
from accc.schemas.common import Out, Schema

Tag = Annotated[str, Field(min_length=1, max_length=100)]


class YouTubeAccountOut(Out):
    channel_id: str
    youtube_channel_id: str
    youtube_title: str
    youtube_handle: str
    status: YouTubeAccountStatus
    status_message: str
    connected_by: str
    connected_at: datetime
    last_used_at: datetime | None


class CategoryOut(Out):
    id: int
    name: str


class YouTubeStatusOut(Out):
    """Is YouTube set up, and which channels are connected (never any token)."""

    configured: bool
    redirect_uri: str
    scopes: list[str]
    categories: list[CategoryOut]
    accounts: list[YouTubeAccountOut]


class SignInOut(Out):
    authorization_url: str


class UploadCreate(Schema):
    asset_id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=TITLE_MAX_CHARS)
    description: str = Field(default="", max_length=5000)
    tags: list[Tag] = Field(default_factory=list, max_length=60)
    category_id: int = DEFAULT_CATEGORY


class UploadOut(Out):
    id: str
    project_id: str
    channel_id: str
    asset_id: str
    status: UploadStatus
    title: str
    description: str
    tags: list[str]
    category_id: int
    language: str
    made_for_kids: bool
    synthetic_media: bool
    privacy: str
    youtube_channel_id: str
    youtube_title: str
    approval_id: str | None
    size_bytes: int
    bytes_sent: int
    attempts: int
    next_attempt_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    youtube_video_id: str | None
    youtube_state: dict[str, str]
    checked_at: datetime | None
    error_code: str | None
    error_message: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def studio_url(self) -> str | None:
        """Where the operator edits the video, and makes it public when ready."""
        if not self.youtube_video_id:
            return None
        return f"https://studio.youtube.com/video/{self.youtube_video_id}/edit"
