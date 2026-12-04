"""File safety rules for worker outputs: names, media types and content signatures."""

from __future__ import annotations

from pathlib import Path

import pytest

from accc.domain.files import content_problem, filename_problem, media_type_problem
from accc_worker.media import encode_png_rgb, encode_wav_pcm16, tone

SRT = b"1\n00:00:00,000 --> 00:00:01,000\nHello\n"


def write(folder: Path, name: str, data: bytes) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    "name", ["image.png", "narration.wav", "a", "A1_b-c.d.srt", "x" * 124 + ".png"]
)
def test_safe_names(name: str) -> None:
    assert filename_problem(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".env",
        "../secret.png",
        "a/b.png",
        "a\\b.png",
        "space name.png",
        "café.png",
        "x" * 129,
        "trailing.",
        "-dash.png",
        "CON",
        "con.png",
        "Nul.wav",
        "COM1.txt",
        "lpt9.json",
        "aux.tar.gz",
    ],
)
def test_unsafe_names(name: str) -> None:
    assert filename_problem(name)


def test_media_type_must_be_known_and_match_the_extension() -> None:
    assert media_type_problem("a.png", "image/png") is None
    assert media_type_problem("a.JPG", "image/jpeg") is None
    assert "must end with .png" in (media_type_problem("a.jpg", "image/png") or "")
    assert "not accepted" in (media_type_problem("a.exe", "application/x-msdownload") or "")


def test_png_content_is_checked(tmp_path: Path) -> None:
    png = encode_png_rgb(2, 2, [b"\x00" * 6, b"\xff" * 6])
    assert content_problem(write(tmp_path, "a.png", png), "image/png", len(png)) is None
    fake = b"not really a png at all"
    problem = content_problem(write(tmp_path, "b.png", fake), "image/png", len(fake))
    assert problem == "content does not look like image/png"


def test_wav_content_is_checked(tmp_path: Path) -> None:
    wav = encode_wav_pcm16(tone(440, 0.05, 8000), 8000)
    assert content_problem(write(tmp_path, "a.wav", wav), "audio/wav", len(wav)) is None
    avi = b"RIFF\x00\x00\x00\x00AVI LIST"
    assert content_problem(write(tmp_path, "b.wav", avi), "audio/wav", len(avi))


@pytest.mark.parametrize(
    ("name", "media_type", "data"),
    [
        ("a.jpg", "image/jpeg", b"\xff\xd8\xff\xe0" + b"0" * 20),
        ("a.webp", "image/webp", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 8),
        ("a.mp3", "audio/mpeg", b"ID3\x04" + b"0" * 20),
        ("b.mp3", "audio/mpeg", b"\xff\xfb\x90\x00" + b"0" * 20),
        ("a.mp4", "video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 20),
        ("a.srt", "application/x-subrip", SRT),
        ("a.vtt", "text/vtt", b"WEBVTT\n\n00:00.000 --> 00:01.000\nHi\n"),
        ("a.json", "application/json", b'{"a": 1}'),
        ("a.txt", "text/plain", "naïve text".encode()),
    ],
)
def test_valid_signatures(tmp_path: Path, name: str, media_type: str, data: bytes) -> None:
    assert content_problem(write(tmp_path, name, data), media_type, len(data)) is None


@pytest.mark.parametrize(
    ("name", "media_type", "data"),
    [
        ("a.srt", "application/x-subrip", b"just some words"),
        ("a.vtt", "text/vtt", b"00:00.000 --> 00:01.000"),
        ("a.json", "application/json", b'{"a":'),
        ("a.txt", "text/plain", b"abc\x00def"),
        ("b.txt", "text/plain", b"\xff\xfe\xfa"),
        ("a.mp4", "video/mp4", b"\x00\x00\x00\x18moov" + b"0" * 20),
    ],
)
def test_invalid_content(tmp_path: Path, name: str, media_type: str, data: bytes) -> None:
    assert content_problem(write(tmp_path, name, data), media_type, len(data))


def test_empty_and_oversized_files(tmp_path: Path) -> None:
    assert content_problem(write(tmp_path, "e.txt", b""), "text/plain", 0) == "file is empty"
    path = write(tmp_path, "big.srt", SRT)
    problem = content_problem(path, "application/x-subrip", 2 * 1024 * 1024 + 1)
    assert problem is not None
    assert "limited to" in problem
