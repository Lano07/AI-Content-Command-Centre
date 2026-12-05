"""The Kokoro voices on offer are the same everywhere (Milestone 5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

from accc.domain.voices import DEFAULT_VOICE, KOKORO_VOICES
from accc.schemas.characters import KokoroVoice

REPO = Path(__file__).resolve().parents[4]


def test_characters_narration_and_the_workflow_offer_the_same_voices() -> None:
    workflow = json.loads(
        (REPO / "workflows" / "voice" / "kokoro-narration.v2.json").read_text("utf-8")
    )
    properties = workflow["parameters"]["properties"]
    assert tuple(properties["voice"]["enum"]) == KOKORO_VOICES
    assert tuple(properties["lines"]["items"]["properties"]["voice"]["enum"]) == KOKORO_VOICES
    assert get_args(KokoroVoice) == KOKORO_VOICES
    assert DEFAULT_VOICE in KOKORO_VOICES
    # The low-graded voices stay out (Kokoro's VOICES.md grades them D or F).
    assert not {"am_adam", "am_santa", "af_jessica", "bf_alice"} & set(KOKORO_VOICES)
