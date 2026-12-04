"""The mock provider: placeholder media for testing the whole pipeline for free.

Nothing here calls a network service or needs a GPU. The outputs are real,
valid files (PNG, WAV, SRT) so every later stage - import, validation,
preview, review, approval - is exercised exactly as it will be for real models.

Test-only parameter ``fail_mode`` simulates failures:
    "none" (default) | "retryable_once" | "retryable_always" | "fatal"
"""

from __future__ import annotations

import colorsys
import hashlib
from array import array

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, RetryableJobError
from accc_worker.media import (
    WordTiming,
    encode_png_rgb,
    encode_wav_pcm16,
    format_srt,
    group_words_into_cues,
    silence,
    tone,
)
from accc_worker.protocol import ProducedFile

SAMPLE_RATE = 24_000  # Kokoro, the planned real narration model, also outputs 24 kHz


def _simulate_failure(ctx: JobContext) -> None:
    mode = ctx.params.get("fail_mode", "none")
    if mode == "retryable_once" and ctx.manifest.attempt == 1:
        raise RetryableJobError("simulated transient failure (first attempt only)")
    if mode == "retryable_always":
        raise RetryableJobError("simulated transient failure")
    if mode == "fatal":
        raise FatalJobError("simulated fatal failure", code="simulated_fatal")


def _simulate_work(ctx: JobContext, seconds: float, label: str) -> None:
    steps = max(1, int(seconds / 0.1))
    for step in range(steps):
        ctx.sleep(seconds / steps)
        ctx.progress(0.8 * (step + 1) / steps, label)


def _palette(seed_text: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    hue = digest[0] / 255
    top = colorsys.hls_to_rgb(hue, 0.30, 0.55)
    bottom = colorsys.hls_to_rgb((hue + 0.12) % 1.0, 0.62, 0.60)
    return (
        tuple(round(c * 255) for c in top),  # type: ignore[return-value]
        tuple(round(c * 255) for c in bottom),
    )


def placeholder_image(ctx: JobContext) -> list[ProducedFile]:
    """A vertical gradient 'scene card' whose colours are derived from the prompt."""
    params = ctx.params
    prompt = str(params["prompt"])
    width = int(params.get("width", 1080))
    height = int(params.get("height", 1920))
    seed = params.get("seed")
    ctx.log(f"placeholder image {width}x{height}")
    _simulate_failure(ctx)
    _simulate_work(ctx, float(params.get("simulate_seconds", 0.5)), "drawing placeholder")

    top, bottom = _palette(f"{prompt}|{seed}")
    margin_x, margin_top, margin_bottom = width // 10, height // 6, height // 6
    rows = []
    for y in range(height):
        t = y / max(1, height - 1)
        bg = bytes(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        if margin_top <= y < height - margin_bottom:
            card = bytes(min(255, c + 40) for c in bg)
            band = (y - margin_top) // max(1, height // 24) % 2 == 0
            if band:
                card = bytes(min(255, c + 12) for c in card)
            rows.append(bg * margin_x + card * (width - 2 * margin_x) + bg * margin_x)
        else:
            rows.append(bg * width)
        if y % 256 == 0:
            ctx.check_cancelled()

    path = ctx.workdir / "scene.png"
    path.write_bytes(encode_png_rgb(width, height, rows))
    ctx.progress(1.0, "image ready")
    return [
        ProducedFile(
            path=path,
            role="image",
            media_type="image/png",
            metadata={
                "width": width,
                "height": height,
                "seed": seed,
                "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            },
        )
    ]


def narration(ctx: JobContext) -> list[ProducedFile]:
    """Mock narration: one soft tone per word, plus SRT captions with matching timing."""
    params = ctx.params
    text = " ".join(str(params["text"]).split())
    if not text:
        raise FatalJobError("text is empty", code="invalid_parameters")
    wpm = int(params.get("words_per_minute", 160))
    ctx.log(f"mock narration at {wpm} wpm")
    _simulate_failure(ctx)
    _simulate_work(ctx, float(params.get("simulate_seconds", 0.5)), "synthesising mock voice")

    word_seconds = 60.0 / wpm
    timings: list[WordTiming] = []
    audio = array("h")
    cursor = 0.0
    lead_in = 0.25
    audio.extend(silence(lead_in, SAMPLE_RATE))
    cursor += lead_in
    for index, word in enumerate(text.split(" ")):
        frequency = 220 + hashlib.sha256(word.encode("utf-8")).digest()[0] % 220
        voiced = word_seconds * 0.72
        audio.extend(tone(frequency, voiced, SAMPLE_RATE))
        audio.extend(silence(word_seconds - voiced, SAMPLE_RATE))
        timings.append(WordTiming(word, cursor, cursor + voiced))
        cursor += word_seconds
        if word.endswith((".", "!", "?")):
            audio.extend(silence(0.35, SAMPLE_RATE))
            cursor += 0.35
        if index % 20 == 0:
            ctx.check_cancelled()
    audio.extend(silence(0.25, SAMPLE_RATE))
    duration = len(audio) / SAMPLE_RATE

    wav_path = ctx.workdir / "narration.wav"
    wav_path.write_bytes(encode_wav_pcm16(audio, SAMPLE_RATE))
    cues = group_words_into_cues(timings)
    srt_path = ctx.workdir / "captions.srt"
    srt_path.write_text(format_srt(cues), encoding="utf-8", newline="\n")
    ctx.progress(1.0, "narration ready")
    return [
        ProducedFile(
            path=wav_path,
            role="narration",
            media_type="audio/wav",
            metadata={
                "duration_seconds": round(duration, 3),
                "sample_rate": SAMPLE_RATE,
                "voice": params.get("voice", "mock-neutral"),
                "words": len(timings),
            },
        ),
        ProducedFile(
            path=srt_path,
            role="captions",
            media_type="application/x-subrip",
            metadata={"cues": len(cues)},
        ),
    ]
