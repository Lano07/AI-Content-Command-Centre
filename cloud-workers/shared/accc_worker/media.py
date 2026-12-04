"""Small, dependency-free media encoders used by the mock provider.

- ``encode_png_rgb``: write an 8-bit RGB PNG from raw rows.
- ``encode_wav_pcm16``: write a mono 16-bit PCM WAV file.
- ``format_srt`` / ``group_words_into_cues``: build SRT captions from word timings.

These are deliberately simple and fully deterministic so tests can check them.
"""

from __future__ import annotations

import io
import math
import struct
import wave
import zlib
from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def encode_png_rgb(width: int, height: int, rows: Iterable[bytes]) -> bytes:
    """Encode raw RGB rows (each ``width * 3`` bytes) as a PNG file."""
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    expected = width * 3
    raw = bytearray()
    count = 0
    for row in rows:
        if len(row) != expected:
            raise ValueError(f"row {count} has {len(row)} bytes, expected {expected}")
        raw += b"\x00"  # filter type 0 (None) for each scanline
        raw += row
        count += 1
    if count != height:
        raise ValueError(f"got {count} rows, expected {height}")
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _png_chunk(b"IEND", b"")
    )


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Read width and height from a PNG header."""
    if not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def encode_wav_pcm16(samples: array, sample_rate: int) -> bytes:
    """Encode mono signed 16-bit samples as a WAV file."""
    if samples.typecode != "h":
        raise ValueError("samples must be an array('h')")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        data = samples
        if data.itemsize != 2:  # pragma: no cover - platform guard
            raise ValueError("unexpected sample size")
        # WAV is little-endian; array uses native order, so swap on big-endian machines.
        if struct.pack("=h", 1) != struct.pack("<h", 1):  # pragma: no cover
            data = array("h", samples)
            data.byteswap()
        wav.writeframes(data.tobytes())
    return buffer.getvalue()


def tone(frequency: float, seconds: float, sample_rate: int, amplitude: float = 0.18) -> array:
    """A soft sine tone with short fades (no clicks)."""
    count = max(0, int(seconds * sample_rate))
    fade = min(int(0.008 * sample_rate), count // 2)
    peak = amplitude * 32767
    step = 2 * math.pi * frequency / sample_rate
    out = array("h", bytes(2 * count))
    for i in range(count):
        envelope = 1.0
        if i < fade:
            envelope = i / fade
        elif i >= count - fade:
            envelope = (count - 1 - i) / fade if fade else 1.0
        out[i] = int(peak * envelope * math.sin(step * i))
    return out


def silence(seconds: float, sample_rate: int) -> array:
    return array("h", bytes(2 * max(0, int(seconds * sample_rate))))


@dataclass(frozen=True)
class WordTiming:
    word: str
    start: float
    end: float


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def group_words_into_cues(
    words: Sequence[WordTiming], max_chars: int = 32, max_words: int = 7
) -> list[Cue]:
    """Group timed words into short caption cues suitable for vertical video."""
    cues: list[Cue] = []
    current: list[WordTiming] = []

    def flush() -> None:
        if current:
            cues.append(Cue(current[0].start, current[-1].end, " ".join(w.word for w in current)))
            current.clear()

    for timing in words:
        candidate = " ".join([*(w.word for w in current), timing.word])
        if current and (len(candidate) > max_chars or len(current) >= max_words):
            flush()
        current.append(timing)
        if timing.word.endswith((".", "!", "?")):
            flush()
    flush()
    return cues


def _srt_time(seconds: float) -> str:
    millis = max(0, round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_srt(cues: Sequence[Cue]) -> str:
    """Format cues as an SRT document (UTF-8 text, LF line endings)."""
    blocks = []
    for index, cue in enumerate(cues, start=1):
        blocks.append(f"{index}\n{_srt_time(cue.start)} --> {_srt_time(cue.end)}\n{cue.text}\n")
    return "\n".join(blocks)
