"""Kokoro narration (engine ``kokoro``): text -> narration WAV, SRT captions, word timings.

The speech itself is made by ``tools/kokoro/synthesize.py`` in its own isolated
environment. This handler prepares the sentences, runs that script, then joins the
audio and works out the timing with the standard library (``accc_worker.narration``).
"""

from __future__ import annotations

import json
from array import array

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError
from accc_worker.narration import (
    Timed,
    group_captions,
    read_wav,
    speech_span,
    split_sentences,
    time_words,
    to_srt,
    write_wav,
)
from accc_worker.process import run_tool
from accc_worker.protocol import ProducedFile

TAIL_SECONDS = 0.3


def language_of(voice: str) -> str:
    """Kokoro's English voices start with ``a`` (American) or ``b`` (British)."""
    return "en-gb" if voice.startswith("b") else "en-us"


def narration(ctx: JobContext) -> list[ProducedFile]:
    params = ctx.params
    tools = ctx.tools
    python, model, voices = tools.kokoro_python, tools.kokoro_model, tools.kokoro_voices
    script = tools.kokoro_dir / "synthesize.py" if tools.kokoro_dir else None
    for path, what in (
        (python, "environment"),
        (script, "script"),
        (model, "model"),
        (voices, "voices"),
    ):
        if path is None or not path.is_file():
            raise FatalJobError(
                f"Kokoro {what} not found; run `uv run accc tools install`", code="tool_missing"
            )
    assert python and script and model and voices  # narrowed above
    # The tool runs inside the job's work folder, so every path must be absolute. Not
    # resolve(): following the environment's python symlink would leave the environment.
    python, script, model, voices = (p.absolute() for p in (python, script, model, voices))

    sentences = split_sentences(str(params["text"]))
    if not sentences:
        raise FatalJobError("the narration text is empty", code="empty_text")
    voice = str(params.get("voice", "af_heart"))
    speed = float(params.get("speed", 1.0))
    pause = float(params.get("sentence_pause", 0.35))
    ctx.log(f"kokoro: {len(sentences)} sentence(s), voice {voice}, speed {speed}")

    request = ctx.workdir / "request.json"
    request.write_text(
        json.dumps(
            {"voice": voice, "lang": language_of(voice), "speed": speed, "chunks": sentences}
        ),
        encoding="utf-8",
    )
    out = ctx.workdir / "speech"
    ctx.progress(0.05, "loading Kokoro")

    def on_line(line: str) -> None:
        try:
            update = json.loads(line)
            done, total = int(update["done"]), int(update["total"])
        except (ValueError, KeyError, TypeError):
            return
        ctx.progress(0.05 + 0.85 * done / total, f"spoke sentence {done} of {total}")

    run_tool(
        ctx,
        [
            str(python),
            str(script),
            "--model",
            str(model),
            "--voices",
            str(voices),
            "--request",
            str(request),
            "--out-dir",
            str(out),
        ],
        cwd=ctx.workdir,
        label="kokoro",
        on_line=on_line,
    )
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    rate = int(result["sample_rate"])

    samples: array[int] = array("h")
    words: list[Timed] = []
    spans: list[Timed] = []
    offset = 0.0
    for index, (sentence, chunk) in enumerate(zip(sentences, result["chunks"], strict=True)):
        pcm = read_wav(out / chunk["file"])
        start, end, gaps = speech_span(pcm)
        shifted = [(offset + a, offset + b) for a, b in gaps]
        words += time_words(
            sentence.split(), chunk.get("phonemes", ""), offset + start, offset + end, shifted
        )
        spans.append(Timed(sentence, offset + start, offset + end))
        samples.extend(pcm.samples)
        offset += pcm.duration
        gap = pause if index + 1 < len(sentences) else TAIL_SECONDS
        samples.extend(array("h", bytes(int(gap * rate) * 2)))
        offset += int(gap * rate) / rate
    ctx.check_cancelled()

    captions = group_captions(
        words,
        max_chars=int(params.get("caption_max_chars", 24)),
        max_words=int(params.get("caption_max_words", 4)),
    )
    duration = len(samples) / rate
    audio_path = ctx.workdir / "narration.wav"
    write_wav(audio_path, samples, rate)
    captions_path = ctx.workdir / "captions.srt"
    captions_path.write_text(to_srt(captions), encoding="utf-8")
    timings_path = ctx.workdir / "timings.json"
    timings_path.write_text(
        json.dumps(
            {
                "duration": round(duration, 3),
                "voice": voice,
                "speed": speed,
                "sentences": [s.to_dict() for s in spans],
                "words": [w.to_dict() for w in words],
                "captions": [c.to_dict() for c in captions],
                "timing": "sentences exact; words estimated from phoneme length",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ctx.progress(1.0, "narration ready")
    ctx.log(f"kokoro: {duration:.1f}s of audio, {len(captions)} caption(s)")
    return [
        ProducedFile(
            path=audio_path,
            role="narration",
            media_type="audio/wav",
            metadata={"duration_seconds": round(duration, 3), "voice": voice, "sample_rate": rate},
        ),
        ProducedFile(
            path=captions_path,
            role="captions",
            media_type="application/x-subrip",
            metadata={"cues": len(captions)},
        ),
        ProducedFile(
            path=timings_path,
            role="timings",
            media_type="application/json",
            metadata={"words": len(words), "sentences": len(spans)},
        ),
    ]
