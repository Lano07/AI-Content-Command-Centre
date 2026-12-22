"""Handler registry: maps (engine, workflow key) to the function that runs it."""

from __future__ import annotations

from collections.abc import Callable

from accc_worker.context import JobContext
from accc_worker.handlers import ffmpeg, kaggle, kaggle_clips, kokoro, mock
from accc_worker.protocol import ProducedFile

Handler = Callable[[JobContext], list[ProducedFile]]

_REGISTRY: dict[tuple[str, str], Handler] = {
    ("mock", "mock.placeholder-image"): mock.placeholder_image,
    ("mock", "mock.narration"): mock.narration,
    ("kokoro", "voice.kokoro-narration"): kokoro.narration,
    ("ffmpeg", "editing.vertical-short"): ffmpeg.vertical_short,
    ("ffmpeg", "editing.animated-episode"): ffmpeg.animated_episode,
    ("diffusers", "image.sdxl-scenes"): kaggle.scene_images,
    ("diffusers", "image.character-sheet"): kaggle.character_sheets,
    ("diffusers", "video.wan-scenes"): kaggle_clips.scene_clips,
}


def get_handler(engine: str, workflow_key: str) -> Handler | None:
    return _REGISTRY.get((engine, workflow_key))


def supported_engines() -> list[str]:
    return sorted({engine for engine, _ in _REGISTRY})


def supported_workflows() -> list[str]:
    return sorted(f"{engine}:{key}" for engine, key in _REGISTRY)
