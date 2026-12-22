"""File safety: which files a job may return, and checking they are what they claim to be.

A worker says "this is a PNG"; the command centre does not take its word for it.
Every imported file must have a safe, portable name, an extension matching its
media type, and content whose signature (magic bytes) or structure matches.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from accc.domain.enums import AssetKind

#: A finished video: the only file with an editorial checklist, and the only kind to upload.
FINISHED_VIDEO_ROLE = "video"
#: A scene's clip: a few seconds of video made from its picture (ADR-037). An ingredient
#: of a video, like a picture, so it needs no checklist of its own.
SCENE_CLIP_ROLE = "clips"

# Same rule as the worker runtime (accc_worker.protocol.SAFE_FILENAME).
SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_SRT_TIMING = re.compile(r"^\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}\s*$", re.MULTILINE)


def filename_problem(name: str) -> str | None:
    """Return why a filename is not allowed, or ``None`` if it is fine."""
    if not SAFE_FILENAME.fullmatch(name):
        return (
            "file names may only use letters, digits, '.', '_' and '-', must start with a "
            "letter or digit, and be at most 128 characters"
        )
    if name.endswith("."):
        return "file names must not end with a dot"
    stem = name.split(".", 1)[0].upper()
    if stem in WINDOWS_RESERVED_NAMES:
        return f"'{stem}' is a reserved device name on Windows"
    return None


def _head(path: Path, size: int = 64) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


def _text(path: Path) -> str | None:
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    return None if "\x00" in text else text


def _is_png(path: Path) -> bool:
    head = _head(path, 16)
    return head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR"


def _is_jpeg(path: Path) -> bool:
    return _head(path, 3) == b"\xff\xd8\xff"


def _is_webp(path: Path) -> bool:
    head = _head(path, 12)
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def _is_wav(path: Path) -> bool:
    head = _head(path, 12)
    return head[:4] == b"RIFF" and head[8:12] == b"WAVE"


def _is_mp3(path: Path) -> bool:
    head = _head(path, 3)
    return head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)


def _is_mp4(path: Path) -> bool:
    return _head(path, 12)[4:8] == b"ftyp"


def _is_srt(path: Path) -> bool:
    text = _text(path)
    return text is not None and bool(_SRT_TIMING.search(text))


def _is_vtt(path: Path) -> bool:
    text = _text(path)
    return text is not None and text.startswith("WEBVTT")


def _is_json(path: Path) -> bool:
    text = _text(path)
    if text is None:
        return False
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _is_text(path: Path) -> bool:
    return _text(path) is not None


@dataclass(frozen=True)
class MediaType:
    name: str
    kind: AssetKind
    extensions: tuple[str, ...]
    check: Callable[[Path], bool]
    max_bytes: int | None = None  # None: only the global upload limit applies


_MIB = 1024 * 1024

MEDIA_TYPES: dict[str, MediaType] = {
    m.name: m
    for m in (
        MediaType("image/png", AssetKind.IMAGE, (".png",), _is_png),
        MediaType("image/jpeg", AssetKind.IMAGE, (".jpg", ".jpeg"), _is_jpeg),
        MediaType("image/webp", AssetKind.IMAGE, (".webp",), _is_webp),
        MediaType("audio/wav", AssetKind.AUDIO, (".wav",), _is_wav),
        MediaType("audio/mpeg", AssetKind.AUDIO, (".mp3",), _is_mp3),
        MediaType("video/mp4", AssetKind.VIDEO, (".mp4",), _is_mp4),
        MediaType("application/x-subrip", AssetKind.SUBTITLE, (".srt",), _is_srt, 2 * _MIB),
        MediaType("text/vtt", AssetKind.SUBTITLE, (".vtt",), _is_vtt, 2 * _MIB),
        MediaType("application/json", AssetKind.DATA, (".json",), _is_json, 5 * _MIB),
        MediaType("text/plain", AssetKind.TEXT, (".txt",), _is_text, 5 * _MIB),
    )
}


def media_type_problem(filename: str, media_type: str) -> str | None:
    """Check the declared media type is known and matches the file extension."""
    info = MEDIA_TYPES.get(media_type)
    if info is None:
        return f"media type '{media_type}' is not accepted"
    if not filename.lower().endswith(info.extensions):
        return f"'{filename}' must end with {' or '.join(info.extensions)} for {media_type}"
    return None


def content_problem(path: Path, media_type: str, size: int) -> str | None:
    """Check the file's size limit and that its content matches the declared type."""
    info = MEDIA_TYPES.get(media_type)
    if info is None:
        return f"media type '{media_type}' is not accepted"
    if size == 0:
        return "file is empty"
    if info.max_bytes is not None and size > info.max_bytes:
        return f"{media_type} files are limited to {info.max_bytes} bytes"
    if not info.check(path):
        return f"content does not look like {media_type}"
    return None
