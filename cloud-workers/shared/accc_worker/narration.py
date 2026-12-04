"""Narration helpers: sentences, word timing, captions and WAV files (standard library only).

Kokoro synthesises one sentence at a time, so every sentence's start and end are
exact. Inside a sentence the released model reports no timing, so word times are
estimated: each word gets a share of the sentence's speech in proportion to its
length in phonemes (or letters), and silent gaps that line up with commas are used
as anchors. That is accurate enough for short burned-in captions.
"""

from __future__ import annotations

import re
import sys
import wave
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

#: Marks after which a speaker pauses inside a sentence.
CLAUSE_MARKS = (",", ";", ":", "\u2014", "\u2013", "\u2026")  # also em dash, en dash, ellipsis
# Split after . ! ? or an ellipsis, also when a closing quote or bracket follows it;
# the quote stays with its sentence (look-behinds consume nothing).
_SENTENCE_END = re.compile(r"(?<=[.!?\u2026])\s+|(?<=[.!?\u2026][\"'\u201d\u2019)\]])\s+")
_STRESS = str.maketrans("", "", "ˈˌːˑ")
MAX_CHUNK_CHARS = 300
WINDOW_SECONDS = 0.01
MIN_GAP_SECONDS = 0.08


@dataclass(frozen=True)
class Timed:
    text: str
    start: float
    end: float

    def to_dict(self) -> dict[str, object]:
        return {"text": self.text, "start": round(self.start, 3), "end": round(self.end, 3)}


# -- text --------------------------------------------------------------------------------


def split_sentences(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split narration into sentences; very long sentences are split at clause marks."""
    sentences: list[str] = []
    for paragraph in re.split(r"\n\s*\n|\r\n\s*\r\n", text):
        flat = " ".join(paragraph.split())
        for sentence in _SENTENCE_END.split(flat):
            if sentence.strip():
                sentences.extend(_split_long(sentence.strip(), max_chars))
    return sentences


def _split_long(sentence: str, max_chars: int) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    parts, current = [], ""
    for word in sentence.split():
        candidate = f"{current} {word}".strip()
        if len(candidate) > max_chars and current:
            parts.append(current)
            current = word
        else:
            current = candidate
        if current.endswith(CLAUSE_MARKS) and len(current) > max_chars // 2:
            parts.append(current)
            current = ""
    if current:
        parts.append(current)
    return parts


def caption_text(word: str) -> str:
    """How a word appears in a caption: trailing commas and full stops removed."""
    return word.rstrip(".,;:").strip() or word


# -- audio --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pcm:
    """16-bit mono audio."""

    samples: array[int]
    rate: int

    @property
    def duration(self) -> float:
        return len(self.samples) / self.rate


def read_wav(path: Path) -> Pcm:
    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path.name}: expected 16-bit mono audio")
        frames = handle.readframes(handle.getnframes())
        rate = handle.getframerate()
    samples = array("h")
    samples.frombytes(frames)
    if sys.byteorder == "big":  # WAV data is little-endian
        samples.byteswap()
    return Pcm(samples, rate)


def write_wav(path: Path, samples: array[int], rate: int) -> None:
    data = array("h", samples)
    if sys.byteorder == "big":
        data.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data.tobytes())


def _window_levels(pcm: Pcm) -> list[int]:
    size = max(1, int(pcm.rate * WINDOW_SECONDS))
    return [
        max(map(abs, pcm.samples[i : i + size]), default=0)
        for i in range(0, len(pcm.samples), size)
    ]


def speech_span(pcm: Pcm) -> tuple[float, float, list[tuple[float, float]]]:
    """Start and end of speech, and the silent gaps inside it (all in seconds)."""
    levels = _window_levels(pcm)
    if not levels:
        return 0.0, 0.0, []
    threshold = max(300, int(max(levels) * 0.04))
    loud = [i for i, level in enumerate(levels) if level >= threshold]
    if not loud:
        return 0.0, pcm.duration, []
    first, last = loud[0], loud[-1]
    gaps, run_start = [], None
    min_windows = int(MIN_GAP_SECONDS / WINDOW_SECONDS)
    for i in range(first, last + 1):
        quiet = levels[i] < threshold
        if quiet and run_start is None:
            run_start = i
        elif not quiet and run_start is not None:
            if i - run_start >= min_windows:
                gaps.append((run_start * WINDOW_SECONDS, i * WINDOW_SECONDS))
            run_start = None
    end = min(pcm.duration, (last + 1) * WINDOW_SECONDS)
    return first * WINDOW_SECONDS, end, gaps


# -- timing ------------------------------------------------------------------------------


def word_weights(words: Sequence[str], phonemes: str = "") -> list[float]:
    """Relative speaking time of each word: phoneme counts when they line up, else letters."""
    groups = phonemes.split()
    if groups and len(groups) == len(words):
        sizes = [len(re.sub(r"[^\w]", "", g.translate(_STRESS))) for g in groups]
    else:
        sizes = [len(re.sub(r"[^\w]", "", w)) for w in words]
    weights = []
    for word, size in zip(words, sizes, strict=True):
        pause = 1.5 if word.endswith(CLAUSE_MARKS) else 0.0
        weights.append(max(size, 1) + 1.0 + pause)
    return weights


def _spread(
    words: Sequence[str], weights: Sequence[float], start: float, end: float
) -> list[Timed]:
    total = sum(weights) or 1.0
    timed, cursor = [], start
    for word, weight in zip(words, weights, strict=True):
        length = (end - start) * weight / total
        timed.append(Timed(word, cursor, cursor + length))
        cursor += length
    return timed


def time_words(
    words: Sequence[str],
    phonemes: str,
    start: float,
    end: float,
    gaps: Sequence[tuple[float, float]],
) -> list[Timed]:
    """Word times within one sentence spoken between ``start`` and ``end`` seconds."""
    if not words:
        return []
    weights = word_weights(words, phonemes)
    breaks = [i for i, w in enumerate(words[:-1]) if w.endswith(CLAUSE_MARKS)]
    if not breaks or len(breaks) != len(gaps):
        return _spread(words, weights, start, end)
    # A silent gap for every clause mark: each clause is placed between two gaps.
    timed: list[Timed] = []
    edges = [start, *(g for gap in gaps for g in gap), end]
    first = 0
    for n, last in enumerate([*breaks, len(words) - 1]):
        seg_start, seg_end = edges[2 * n], edges[2 * n + 1]
        timed += _spread(words[first : last + 1], weights[first : last + 1], seg_start, seg_end)
        first = last + 1
    return timed


# -- captions ------------------------------------------------------------------------------


def group_captions(
    words: Sequence[Timed], max_chars: int = 24, max_words: int = 4, hold: float = 0.3
) -> list[Timed]:
    """Group timed words into short caption lines, breaking after punctuation."""
    cues: list[list[Timed]] = []
    for word in words:
        text = caption_text(word.text)
        current = cues[-1] if cues else None
        if current is not None:
            joined = " ".join(caption_text(w.text) for w in current)
            after_mark = current[-1].text.endswith((*CLAUSE_MARKS, ".", "!", "?"))
            if len(current) < max_words and len(f"{joined} {text}") <= max_chars and not after_mark:
                current.append(word)
                continue
        cues.append([word])
    captions = []
    for i, cue in enumerate(cues):
        start, end = cue[0].start, cue[-1].end
        if i + 1 < len(cues):
            following = cues[i + 1][0].start
            end = following if following - end <= hold else end + hold
        else:
            end += hold  # let the last line stay readable for a moment
        captions.append(Timed(" ".join(caption_text(w.text) for w in cue), start, end))
    return captions


def srt_time(seconds: float) -> str:
    millis = max(0, round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def to_srt(cues: Sequence[Timed]) -> str:
    blocks = [
        f"{i}\n{srt_time(c.start)} --> {srt_time(c.end)}\n{c.text}\n"
        for i, c in enumerate(cues, start=1)
    ]
    return "\n".join(blocks)


def parse_srt(text: str) -> list[Timed]:
    """Read SRT cues (used by the renderer to burn captions in)."""
    cues = []
    pattern = re.compile(
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
    )
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = [line for line in block.split("\n") if line.strip()]
        for index, line in enumerate(lines):
            match = pattern.search(line)
            if match:
                h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())
                start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
                end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
                body = " ".join(lines[index + 1 :]).strip()
                if body and end > start:
                    cues.append(Timed(body, start, end))
                break
    return cues
