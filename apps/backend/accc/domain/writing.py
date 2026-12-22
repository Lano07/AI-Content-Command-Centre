"""Script and storyboard rules that need no database: words, timing and scene splits.

A storyboard reuses the approved script's exact words, split into scenes (ADR-025). The
narration engine splits text into words at whitespace, and so does this module, so the
number of words in each scene says exactly where that scene starts in the narration's
timings file.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")

#: Kokoro at speed 1.0 says about this many words a second, pauses between sentences
#: included (measured: 104 words in 35.4 s with the voice af_heart; ADR-025).
WORDS_PER_SECOND = 2.9

#: Scenes an SDXL job draws at most (``image.sdxl-scenes`` v1 accepts 8 scenes).
SCENES_PER_IMAGE_JOB = 8

#: Clips a moving-scenes job makes at most (``video.wan-scenes`` v1): their pictures travel
#: inside the job's script, and Kaggle refuses a script over 1 MB (ADR-037).
SCENES_PER_CLIP_JOB = 8

#: Images the vertical Short renderer accepts at most.
MAX_SCENES = 30


def spoken_words(text: str) -> list[str]:
    """The words as the narration engine counts them: split at any whitespace."""
    return text.split()


def estimate_seconds(word_count: int, speed: float = 1.0) -> float:
    """Roughly how long the narration will last, pauses included."""
    rate = WORDS_PER_SECOND * (speed if speed > 0 else 1.0)
    return round(word_count / rate, 1)


def scene_problems(script_body: str, narrations: Sequence[str]) -> list[str]:
    """What stops these scene narrations from being the script's exact words, in order.

    Returns an empty list when they match. Stops at the first difference, because every
    word after it would differ too.
    """
    expected = spoken_words(script_body)
    position = 0
    for number, narration in enumerate(narrations, start=1):
        words = spoken_words(narration)
        if not words:
            return [f"scene {number} has no narration"]
        for offset, word in enumerate(words):
            index = position + offset
            if index >= len(expected):
                return [f"scene {number} goes past the end of the script (at '{word}')"]
            if word != expected[index]:
                return [
                    f"scene {number}: the script has '{expected[index]}' where the scene has "
                    f"'{word}' (word {index + 1} of the script); scenes must reuse the "
                    "approved script's exact words, in order"
                ]
        position += len(words)
    if position < len(expected):
        missing = " ".join(expected[position : position + 8])
        return [f"the scenes stop before the end of the script; next words: '{missing} ...'"]
    return []


def scene_word_counts(narrations: Sequence[str]) -> list[int]:
    """How many narration words each scene covers: where each image starts in the video."""
    return [len(spoken_words(narration)) for narration in narrations]


def chunks(items: Sequence[T], size: int) -> list[list[T]]:
    """Consecutive groups of at most ``size`` items (scenes per image job)."""
    return [list(items[start : start + size]) for start in range(0, len(items), size)]
