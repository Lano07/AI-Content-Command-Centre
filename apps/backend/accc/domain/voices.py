"""The Kokoro-82M voices the command centre offers (weights: Apache-2.0).

The better-graded English voices from Kokoro's VOICES.md (checked 5 Dec 2026): grades A to
C+; the D and F voices are left out. Kokoro has no children's voices. The first letter is
the accent (a: American, b: British), the second the voice (f: female, m: male).
"""

from __future__ import annotations

KOKORO_VOICES: tuple[str, ...] = (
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
)
DEFAULT_VOICE = "af_heart"
