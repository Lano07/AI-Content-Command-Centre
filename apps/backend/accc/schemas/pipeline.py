"""Request and response bodies of the production pipeline (Milestone 4).

AI Studio requests, research sources, script and storyboard versions, productions,
editorial reviews and the creative library.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from accc.domain.enums import (
    CheckSeverity,
    CommercialUse,
    DraftStatus,
    ImageSource,
    LibraryKind,
    LibraryStatus,
    ProductionStatus,
    RequestKind,
    RequestStatus,
)
from accc.schemas.common import Out, Schema

# -- AI Studio --------------------------------------------------------------------------


class RequestCreate(Schema):
    channel_id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    brief: str = Field(default="", max_length=10_000)


class RequestDecision(Schema):
    decision: Literal["accept", "decline"]
    note: str = Field(default="", max_length=2000)


class RequestOut(Out):
    id: str
    channel_id: str
    kind: RequestKind
    status: RequestStatus
    title: str
    brief: str
    project_id: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str


# -- research -----------------------------------------------------------------------


class SourceCreate(Schema):
    url: str = Field(min_length=8, max_length=2000)
    title: str = Field(min_length=1, max_length=300)
    publisher: str = Field(default="", max_length=200)
    accessed_on: date | None = None
    excerpt: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=2000)


class SourceOut(Out):
    id: str
    project_id: str
    url: str
    title: str
    publisher: str
    accessed_on: date
    excerpt: str
    notes: str
    created_by: str
    created_at: datetime


# -- scripts and storyboards ----------------------------------------------------------


class CheckOut(Out):
    code: str
    severity: CheckSeverity
    message: str
    project_id: str | None = None
    score: float | None = None


class Claim(Schema):
    text: str = Field(min_length=1, max_length=500)
    source_ids: list[str] = Field(default_factory=list, max_length=10)


class ClaimOut(Out):
    text: str
    source_ids: list[str]


class ScriptCreate(Schema):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    notes: str = Field(default="", max_length=5000)
    claims: list[Claim] = Field(default_factory=list, max_length=50)


class ScriptOut(Out):
    id: str
    project_id: str
    version: int
    title: str
    body: str
    notes: str
    claims: list[ClaimOut]
    word_count: int
    estimated_seconds: float
    checks: list[CheckOut]
    status: DraftStatus
    approval_id: str | None
    created_by: str
    created_at: datetime
    decided_at: datetime | None


SceneMotion = Literal[
    "auto", "push_in", "pull_out", "pan_left", "pan_right", "pan_up", "pan_down", "still"
]


CastPosition = Literal["left", "centre", "right"]
Entrance = Literal["none", "slide", "pop"]


class CastIn(Schema):
    """A character on screen in a scene (Milestone 5)."""

    character_id: str = Field(min_length=1, max_length=40)
    pose: str = Field(min_length=1, max_length=40)
    position: CastPosition = "centre"
    enter: Entrance = "none"
    scale: float = Field(default=1.0, ge=0.4, le=1.6)
    flip: bool = False


class SceneIn(Schema):
    narration: str = Field(min_length=1, max_length=2000)
    visual: str = Field(min_length=1, max_length=400)
    notes: str = Field(default="", max_length=500)
    #: The camera move while this scene is on screen ("auto": the next in turn).
    motion: SceneMotion = "auto"
    #: What moves when the picture becomes a video clip (Milestone 8): "the emus sprint
    #: through the wheat, dust flying". Blank: gentle natural movement.
    action: str = Field(default="", max_length=400)
    #: Episodes (Milestone 5): who says this scene's words (a character id; none: the
    #: narrator), and who stands on screen. The visual then describes the empty setting.
    speaker: str | None = Field(default=None, max_length=40)
    cast: list[CastIn] = Field(default_factory=list, max_length=3)


class StoryboardCreate(Schema):
    script_id: str | None = Field(default=None, max_length=40)
    style: str = Field(default="", max_length=400)
    negative_prompt: str = Field(default="", max_length=400)
    scenes: list[SceneIn] = Field(min_length=1, max_length=30)
    notes: str = Field(default="", max_length=5000)


class CastOut(Out):
    character_id: str
    character: str
    version: int
    pose: str
    position: str
    enter: str
    scale: float
    flip: bool


class SceneOut(Out):
    narration: str
    visual: str
    notes: str
    words: int
    motion: str = "auto"
    action: str = ""
    speaker: str | None = None
    speaker_name: str | None = None
    cast: list[CastOut] = []


class StoryboardOut(Out):
    id: str
    project_id: str
    script_id: str
    version: int
    style: str
    negative_prompt: str
    scenes: list[SceneOut]
    notes: str
    checks: list[CheckOut]
    status: DraftStatus
    approval_id: str | None
    created_by: str
    created_at: datetime
    decided_at: datetime | None


# -- productions ----------------------------------------------------------------------


class ProduceRequest(Schema):
    images: ImageSource | None = None
    voice: str | None = Field(default=None, max_length=40)
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    music_asset_id: str | None = Field(default=None, max_length=40)
    #: Turn the pictures into video clips before rendering (ADR-037). Unset: the channel
    #: profile's ``moving_scenes``, else yes for a Short with SDXL pictures.
    moving_scenes: bool | None = None


class AnimateRequest(Schema):
    #: Scenes to bring to life (numbers from 1). Unset: every scene that has no clip of the
    #: picture it uses yet.
    scenes: list[Annotated[int, Field(ge=1, le=30)]] | None = Field(
        default=None, min_length=1, max_length=30
    )
    #: What moves, for this run only: scene number -> text (else the storyboard's "action").
    actions: dict[str, Annotated[str, Field(min_length=1, max_length=400)]] = Field(
        default_factory=dict, max_length=30
    )
    #: A fixed seed repeats a run; unset, every run looks a little different.
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)


class RenderRequest(Schema):
    motion: Literal["ken_burns", "still"] | None = None
    music_volume_db: float | None = Field(default=None, ge=-40, le=-6)
    # Style (render v3); unset means the channel profile's choice, else the workflow default.
    caption_style: Literal["pop", "classic"] | None = None
    transition: Literal["fade", "dip", "slide", "zoom", "cut"] | None = None
    grade: Literal["cinematic", "warm", "cool", "vivid", "none"] | None = None
    whoosh: bool | None = None


class TakeOut(Out):
    asset_id: str
    take: int
    seed: int | None
    status: str
    content_url: str


class SceneClipOut(Out):
    asset_id: str
    #: The picture this clip was made from.
    picture_asset_id: str | None
    action: str
    seconds: float
    seed: int | None
    status: str
    content_url: str


class SceneTakesOut(Out):
    scene: int
    visual: str
    #: What moves in this scene, when it becomes a clip.
    action: str
    #: The take the video will use (the chosen one, else the first approved take).
    chosen: str | None
    takes: list[TakeOut]
    #: The clip that plays instead of the picture (none: the picture, with a camera move).
    chosen_clip: str | None
    clips: list[SceneClipOut]
    #: A clip is being made, or waits for the operator's approval or review.
    clip_on_its_way: bool


class TakeChoices(Schema):
    #: Scene number (from 1) -> the asset id of the take to use.
    choices: dict[str, str] = Field(default_factory=dict, max_length=30)
    #: Scene number -> the clip to play; null: show the still picture instead.
    clips: dict[str, str | None] = Field(default_factory=dict, max_length=30)


class ProductionOut(Out):
    id: str
    project_id: str
    storyboard_id: str
    status: ProductionStatus
    image_source: ImageSource
    settings: dict[str, Any]
    narration_job_id: str | None
    image_job_ids: list[str]
    #: The jobs that turned scenes into clips, oldest first (ADR-037).
    clip_job_ids: list[str]
    render_job_id: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    #: Where it stands, worked out from its jobs and files (see services.productions).
    stage: str
    stage_message: str


# -- editorial review ------------------------------------------------------------------


class ChecklistItemOut(Out):
    key: str
    label: str
    kind: Literal["auto", "manual"]
    #: auto: pass | warn | fail | n/a; manual: checked | unchecked
    state: str
    detail: str
    checked_by: str | None = None
    checked_at: str | None = None


class Finding(Schema):
    severity: Literal["info", "minor", "major", "blocker"]
    area: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=1, max_length=1000)


class QualityReport(Schema):
    summary: str = Field(min_length=1, max_length=3000)
    recommendation: Literal["approve", "fix", "reject"]
    findings: list[Finding] = Field(default_factory=list, max_length=50)


class EditorialUpdate(Schema):
    #: Manual item keys and whether they are ticked.
    answers: dict[str, bool] = Field(default_factory=dict)
    synthetic_media: bool | None = None
    notes: str | None = Field(default=None, max_length=5000)


class EditorialOut(Out):
    asset_id: str
    project_id: str
    items: list[ChecklistItemOut]
    synthetic_media: bool | None
    notes: str
    report: dict[str, Any]
    #: True when the video may be approved: every manual item ticked, the synthetic-media
    #: decision made, and no automatic item failing.
    complete: bool
    missing: list[str]


# -- creative library -------------------------------------------------------------------


class LibraryItemOut(Out):
    id: str
    kind: LibraryKind
    title: str
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    licence: str
    commercial_use: CommercialUse
    attribution: str
    source_url: str
    author: str
    verified_on: date | None
    notes: str
    status: LibraryStatus
    created_by: str
    created_at: datetime
    content_url: str


class LibraryItemUpdate(Schema):
    status: LibraryStatus | None = None
    notes: str | None = Field(default=None, max_length=2000)


class MusicChoice(Schema):
    library_item_id: str = Field(min_length=1, max_length=40)
