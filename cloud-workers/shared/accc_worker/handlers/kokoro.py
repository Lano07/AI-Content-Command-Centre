"""Kokoro narration (engine ``kokoro``): text -> narration WAV, SRT captions, word timings.

The speech itself is made by ``tools/kokoro/synthesize.py`` in its own isolated
environment. This handler prepares the sentences, runs that script, then joins the
audio and works out the timing with the standard library (``accc_worker.narration``).

Version 2 also takes ``lines``: dialogue, each line with its own voice (a character's, or
the narrator's). The lines are spoken in order, with ``line_pause`` between them, and the
timings say which line each sentence belongs to (Milestone 5).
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
LINE_PAUSE_SECONDS = 0.5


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

    voice = str(params.get("voice", "af_heart"))
    speed = float(params.get("speed", 1.0))
    pause = float(params.get("sentence_pause", 0.35))
    line_pause = float(params.get("line_pause", LINE_PAUSE_SECONDS))
    # (sentence, line number, voice, speed) in speaking order.
    plan: list[tuple[str, int, str, float]] = []
    if params.get("lines"):
        for number, line in enumerate(params["lines"]):
            own_voice = str(line.get("voice") or voice)
            own_speed = float(line.get("speed") or speed)
            plan += [(s, number, own_voice, own_speed) for s in split_sentences(str(line["text"]))]
    else:
        plan = [(s, 0, voice, speed) for s in split_sentences(str(params.get("text", "")))]
    if not plan:
        raise FatalJobError("the narration text is empty", code="empty_text")
    voice_names = sorted({v for _, _, v, _ in plan})
    ctx.log(f"kokoro: {len(plan)} sentence(s), voice(s) {', '.join(voice_names)}, speed {speed}")

    request = ctx.workdir / "request.json"
    request.write_text(
        json.dumps(
            {
                "voice": voice,
                "lang": language_of(voice),
                "speed": speed,
                "chunks": [{"text": t, "voice": v, "speed": sp} for t, _, v, sp in plan],
            }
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
    sentence_lines: list[dict[str, object]] = []
    offset = 0.0
    for index, ((sentence, number, own_voice, _), chunk) in enumerate(
        zip(plan, result["chunks"], strict=True)
    ):
        pcm = read_wav(out / chunk["file"])
        start, end, gaps = speech_span(pcm)
        shifted = [(offset + a, offset + b) for a, b in gaps]
        words += time_words(
            sentence.split(), chunk.get("phonemes", ""), offset + start, offset + end, shifted
        )
        spans.append(Timed(sentence, offset + start, offset + end))
        sentence_lines.append({"line": number, "voice": own_voice})
        samples.extend(pcm.samples)
        offset += pcm.duration
        if index + 1 == len(plan):
            gap = TAIL_SECONDS
        else:
            gap = line_pause if plan[index + 1][1] != number else pause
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
                "voices": voice_names,
                "speed": speed,
                "sentences": [
                    {**s.to_dict(), **extra} for s, extra in zip(spans, sentence_lines, strict=True)
                ],
                "lines": _line_spans(spans, sentence_lines),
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
            metadata={
                "duration_seconds": round(duration, 3),
                "voice": voice,
                "voices": voice_names,
                "sample_rate": rate,
            },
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


def _line_spans(
    spans: list[Timed], sentence_lines: list[dict[str, object]]
) -> list[dict[str, object]]:
    """When each line starts and ends, and whose voice speaks it."""
    lines: dict[int, dict[str, object]] = {}
    for span, extra in zip(spans, sentence_lines, strict=True):
        number = int(str(extra["line"]))
        if number not in lines:
            lines[number] = {"line": number, "voice": extra["voice"], "start": round(span.start, 3)}
        lines[number]["end"] = round(span.end, 3)
    return [lines[n] for n in sorted(lines)]
