"""Narration helpers: sentences, word timing, captions, SRT and WAV (no Kokoro needed)."""

from __future__ import annotations

import math
from array import array
from itertools import pairwise
from pathlib import Path

import pytest

from accc_worker.narration import (
    Timed,
    caption_text,
    group_captions,
    parse_srt,
    read_wav,
    speech_span,
    split_sentences,
    srt_time,
    time_words,
    to_srt,
    word_weights,
    write_wav,
)

RATE = 24000


def test_sentences_are_split_at_full_stops_and_paragraphs() -> None:
    text = 'A fox waits. "Is it safe?" she asks!\n\nThen she runs.'
    assert split_sentences(text) == ["A fox waits.", '"Is it safe?"', "she asks!", "Then she runs."]
    assert split_sentences("   ") == []


def test_very_long_sentences_are_split_at_clause_marks() -> None:
    sentence = ", ".join(["the fox runs far across the frozen field"] * 12) + "."
    parts = split_sentences(sentence, max_chars=120)
    assert len(parts) > 1
    assert all(len(p) <= 120 for p in parts)
    assert " ".join(parts) == sentence


def test_caption_text_drops_trailing_commas_and_stops() -> None:
    assert [caption_text(w) for w in ("dawn.", "fresh,", "safe?", "go!", "...")] == [
        "dawn",
        "fresh",
        "safe?",
        "go!",
        "...",
    ]


def test_word_weights_prefer_phonemes_when_they_line_up() -> None:
    words = ["the", "snow,", "melts"]
    by_phonemes = word_weights(words, "ðə snˈoʊ, mˈɛlts")  # noqa: RUF001 - IPA stress marks
    assert by_phonemes[1] > by_phonemes[0]  # longer word, plus a pause after the comma
    by_letters = word_weights(words, "merged phonemes")  # two groups for three words
    assert by_letters == [4.0, 6.5, 6.0]  # letters + 1, and 1.5 after a comma


def test_words_fill_the_sentence_in_order() -> None:
    timed = time_words(["one", "two", "three"], "", 1.0, 2.0, [])
    assert timed[0].start == 1.0
    assert timed[-1].end == pytest.approx(2.0)
    assert all(a.end == pytest.approx(b.start) for a, b in pairwise(timed))


def test_pauses_anchor_the_words_after_commas() -> None:
    words = ["She", "listens,", "waits,", "and", "leaps."]
    timed = time_words(words, "", 0.0, 3.0, [(0.7, 0.85), (1.3, 1.5)])
    assert timed[1].end == pytest.approx(0.7)  # "listens," ends where the first pause starts
    assert timed[2].start == pytest.approx(0.85)
    assert timed[2].end == pytest.approx(1.3)
    assert timed[3].start == pytest.approx(1.5)
    # When the pauses do not line up with the commas, the words are simply spread out.
    spread = time_words(words, "", 0.0, 3.0, [(0.7, 0.85)])
    assert spread[2].start != pytest.approx(0.85)


SENTENCE = "A red fox steps out, then the extraordinarily quiet world wakes."


def test_captions_are_short_and_break_after_punctuation() -> None:
    words = [Timed(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate(SENTENCE.split())]
    cues = group_captions(words, max_chars=16, max_words=3)
    assert [c.text for c in cues] == [
        "A red fox",
        "steps out",
        "then the",
        "extraordinarily",
        "quiet world",
        "wakes",
    ]
    # A short gap is bridged so captions do not flicker; the last one is held briefly.
    assert cues[0].end == cues[1].start
    assert cues[-1].end == pytest.approx(words[-1].end + 0.3)


def test_srt_round_trip() -> None:
    cues = [Timed("Hello there", 0.0, 1.25), Timed("Second line", 61.5, 3723.004)]
    text = to_srt(cues)
    assert "00:01:01,500 --> 01:02:03,004" in text
    back = parse_srt(text)
    assert [(c.text, round(c.start, 3), round(c.end, 3)) for c in back] == [
        ("Hello there", 0.0, 1.25),
        ("Second line", 61.5, 3723.004),
    ]
    assert srt_time(-1) == "00:00:00,000"
    assert parse_srt("1\r\n00:00:01,000 --> 00:00:02,000\r\nWindows line endings\r\n")[0].text == (
        "Windows line endings"
    )


def tone(seconds: float, amplitude: int = 8000) -> array[int]:
    count = int(seconds * RATE)
    return array(
        "h", (int(amplitude * math.sin(2 * math.pi * 220 * i / RATE)) for i in range(count))
    )


def silence(seconds: float) -> array[int]:
    return array("h", bytes(int(seconds * RATE) * 2))


def test_wav_round_trip_and_speech_span(tmp_path: Path) -> None:
    samples = silence(0.2) + tone(0.5) + silence(0.15) + tone(0.4) + silence(0.3)
    path = tmp_path / "speech.wav"
    write_wav(path, samples, RATE)
    pcm = read_wav(path)
    assert pcm.rate == RATE
    assert pcm.samples == samples
    start, end, gaps = speech_span(pcm)
    assert start == pytest.approx(0.2, abs=0.011)
    assert end == pytest.approx(1.25, abs=0.011)
    assert len(gaps) == 1
    assert gaps[0][0] == pytest.approx(0.7, abs=0.011)
    assert gaps[0][1] == pytest.approx(0.85, abs=0.011)


def test_silence_has_no_speech(tmp_path: Path) -> None:
    path = tmp_path / "quiet.wav"
    write_wav(path, silence(0.5), RATE)
    assert speech_span(read_wav(path)) == (0.0, 0.5, [])
