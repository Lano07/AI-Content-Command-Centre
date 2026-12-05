"""Characters and their versions (Milestone 5, ADR-034)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, computed_field

from accc.domain.enums import CharacterStatus, DraftStatus
from accc.schemas.common import Out, Schema
from accc.schemas.pipeline import CheckOut

#: The voices of ``accc.domain.voices.KOKORO_VOICES`` (a test keeps the two equal).
KokoroVoice = Literal[
    "af_heart",
    "af_bella",
    "af_nicole",
    "af_sarah",
    "af_aoede",
    "af_kore",
    "am_michael",
    "am_fenrir",
    "am_puck",
    "bf_emma",
    "bf_isabella",
    "bm_george",
    "bm_fable",
    "bm_lewis",
]
POSE_NAME = r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$"
HEX_COLOUR = r"^#[0-9A-Fa-f]{6}$"


class Colour(Schema):
    name: str = Field(min_length=1, max_length=40, description="In words, for the image model")
    hex: str = Field(pattern=HEX_COLOUR, description="For people: #RRGGBB")


class VoiceProfile(Schema):
    voice: KokoroVoice = "af_heart"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class Relationship(Schema):
    character_id: str = Field(min_length=1, max_length=40)
    relation: str = Field(min_length=1, max_length=120, description='For example "best friend"')


class PoseIn(Schema):
    name: str = Field(min_length=1, max_length=40, pattern=POSE_NAME)
    asset_id: str = Field(min_length=1, max_length=40)


class CharacterCreate(Schema):
    channel_id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(
        min_length=10, max_length=1000, description="What the character looks like"
    )


class CharacterUpdate(Schema):
    status: CharacterStatus


class PoseSheetRequest(Schema):
    """Ask SDXL (on Kaggle) to draw the character in a few poses, side by side."""

    poses: list[str] = Field(min_length=2, max_length=4)
    description: str | None = Field(default=None, min_length=10, max_length=1000)
    style: str = Field(default="", max_length=300)
    takes: int = Field(default=2, ge=1, le=4)
    seed: int | None = Field(default=None, ge=0, le=4294967295)


class CharacterVersionCreate(Schema):
    description: str = Field(min_length=10, max_length=1000)
    personality: str = Field(default="", max_length=1000)
    palette: list[Colour] = Field(default_factory=list, max_length=8)
    voice: VoiceProfile = Field(default_factory=VoiceProfile)
    relationships: list[Relationship] = Field(default_factory=list, max_length=12)
    poses: list[PoseIn] = Field(min_length=1, max_length=12)
    notes: str = Field(default="", max_length=2000)


class ColourOut(Out):
    name: str
    hex: str


class VoiceOut(Out):
    voice: str
    speed: float


class RelationshipOut(Out):
    character_id: str
    relation: str


class PoseOut(Out):
    name: str
    asset_id: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def content_url(self) -> str:
        return f"/api/assets/{self.asset_id}/content"


class CharacterVersionOut(Out):
    id: str
    character_id: str
    version: int
    description: str
    personality: str
    palette: list[ColourOut]
    voice: VoiceOut
    relationships: list[RelationshipOut]
    poses: list[PoseOut]
    notes: str
    checks: list[CheckOut]
    status: DraftStatus
    approval_id: str | None
    created_by: str
    created_at: datetime
    decided_at: datetime | None


class CharacterOut(Out):
    id: str
    channel_id: str
    name: str
    slug: str
    design_project_id: str
    status: CharacterStatus
    created_by: str
    created_at: datetime
    updated_at: datetime
    #: The newest approved version: what new storyboards use.
    current_version: int | None
    versions: list[CharacterVersionOut]
