from __future__ import annotations

import io
import struct
import wave
import zlib

import pytest

from accc_worker.media import (
    Cue,
    WordTiming,
    encode_png_rgb,
    encode_wav_pcm16,
    format_srt,
    group_words_into_cues,
    png_dimensions,
    silence,
    tone,
)


def _png_chunks(data: bytes) -> dict[bytes, bytes]:
    chunks, offset = {}, 8
    while offset < len(data):
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        (crc,) = struct.unpack(">I", data[offset + 8 + length : offset + 12 + length])
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF
        chunks[kind] = body
        offset += 12 + length
    return chunks


def test_png_roundtrip_pixels() -> None:
    rows = [bytes([255, 0, 0, 0, 255, 0, 0, 0, 255]), bytes([10, 20, 30] * 3)]
    data = encode_png_rgb(3, 2, rows)
    assert png_dimensions(data) == (3, 2)
    raw = zlib.decompress(_png_chunks(data)[b"IDAT"])
    assert raw == b"\x00" + rows[0] + b"\x00" + rows[1]


@pytest.mark.parametrize(
    ("width", "height", "rows"),
    [(0, 1, []), (2, 1, [b"\x00" * 5]), (1, 2, [b"\x00" * 3])],
)
def test_png_rejects_bad_input(width: int, height: int, rows: list[bytes]) -> None:
    with pytest.raises(ValueError):
        encode_png_rgb(width, height, rows)


def test_png_dimensions_rejects_other_files() -> None:
    with pytest.raises(ValueError):
        png_dimensions(b"GIF89a....")


def test_wav_header_and_length() -> None:
    samples = tone(440, 0.5, 24_000)
    samples.extend(silence(0.25, 24_000))
    assert len(samples) == 18_000
    with wave.open(io.BytesIO(encode_wav_pcm16(samples, 24_000))) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 24_000)
        assert wav.getnframes() == 18_000


def test_tone_fades_in_and_out() -> None:
    samples = tone(440, 0.1, 24_000)
    assert samples[0] == 0
    assert abs(samples[-1]) < 200
    assert max(abs(s) for s in samples) > 5000


def test_cues_break_on_sentences_and_length() -> None:
    script = "One two three. Four five six seven eight nine ten eleven twelve"
    words = [WordTiming(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate(script.split())]
    cues = group_words_into_cues(words, max_chars=32, max_words=7)
    assert cues[0].text == "One two three."
    assert all(len(c.text) <= 32 for c in cues)
    assert cues[0].start == 0.0 and cues[0].end == pytest.approx(1.4)


def test_srt_format() -> None:
    text = format_srt([Cue(0.25, 2.5, "Hello"), Cue(3661.0, 3662.123, "World")])
    assert text == (
        "1\n00:00:00,250 --> 00:00:02,500\nHello\n\n2\n01:01:01,000 --> 01:01:02,123\nWorld\n"
    )
