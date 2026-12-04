"""External tools a local worker uses: FFmpeg, the Kokoro environment and a caption font.

Nothing here is installed by the worker. ``uv run accc tools install`` prepares the
Kokoro environment and model files; FFmpeg comes from your system (on Windows:
``winget install Gyan.FFmpeg``). Locations come from environment variables, which
``uv run accc worker`` sets for you, or are found automatically:

    ACCC_FFMPEG, ACCC_FFPROBE   FFmpeg programs (default: found on PATH)
    ACCC_TOOLS_DIR              the repository's ``tools`` folder (holds ``kokoro/``)
    ACCC_MODELS_DIR             downloaded model files (default ``data/models``)
    ACCC_CAPTION_FONT           font file for burned-in captions (default: a bold system font)
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

KOKORO_MODEL_FILE = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILE = "voices-v1.0.bin"

#: Filters and encoders the renderer needs. Full FFmpeg builds have them all.
FFMPEG_FILTERS = ("concat", "drawtext", "ebur128", "loudnorm", "zoompan")
FFMPEG_ENCODERS = ("aac", "libx264")

#: Bold sans-serif fonts that are usually present, per system, in order of preference.
FONT_CANDIDATES = (
    "{windir}/Fonts/arialbd.ttf",
    "{windir}/Fonts/segoeuib.ttf",
    "{windir}/Fonts/calibrib.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
)


@dataclass(frozen=True)
class ToolConfig:
    ffmpeg: str | None = None
    ffprobe: str | None = None
    tools_dir: Path | None = None
    models_dir: Path | None = None
    caption_font: Path | None = None

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> ToolConfig:
        env = os.environ if environ is None else environ
        font = env.get("ACCC_CAPTION_FONT")
        return cls(
            ffmpeg=env.get("ACCC_FFMPEG") or shutil.which("ffmpeg"),
            ffprobe=env.get("ACCC_FFPROBE") or shutil.which("ffprobe"),
            tools_dir=Path(env["ACCC_TOOLS_DIR"]).resolve() if env.get("ACCC_TOOLS_DIR") else None,
            models_dir=Path(env["ACCC_MODELS_DIR"]).resolve()
            if env.get("ACCC_MODELS_DIR")
            else None,
            caption_font=Path(font) if font else find_caption_font(env.get("WINDIR", "C:/Windows")),
        )

    # -- Kokoro ----------------------------------------------------------------------
    @property
    def kokoro_dir(self) -> Path | None:
        return self.tools_dir / "kokoro" if self.tools_dir else None

    @property
    def kokoro_python(self) -> Path | None:
        """The Python of the isolated Kokoro environment (created by ``accc tools install``)."""
        if self.kokoro_dir is None:
            return None
        folder = "Scripts" if sys.platform == "win32" else "bin"
        name = "python.exe" if sys.platform == "win32" else "python"
        return self.kokoro_dir / ".venv" / folder / name

    @property
    def kokoro_model(self) -> Path | None:
        return self.models_dir / "kokoro" / KOKORO_MODEL_FILE if self.models_dir else None

    @property
    def kokoro_voices(self) -> Path | None:
        return self.models_dir / "kokoro" / KOKORO_VOICES_FILE if self.models_dir else None


def find_caption_font(windir: str = "C:/Windows") -> Path | None:
    for pattern in FONT_CANDIDATES:
        candidate = Path(pattern.format(windir=windir))
        if candidate.is_file():
            return candidate
    return None


@dataclass(frozen=True)
class FfmpegInfo:
    version: tuple[int, ...] | None  # None for development builds ("N-12345-g...")
    filters: frozenset[str]
    encoders: frozenset[str]

    @property
    def missing(self) -> list[str]:
        return [f"filter {f}" for f in FFMPEG_FILTERS if f not in self.filters] + [
            f"encoder {e}" for e in FFMPEG_ENCODERS if e not in self.encoders
        ]

    @property
    def reads_options_from_files(self) -> bool:
        """FFmpeg 7+ reads an option's value from a file with ``-/option file``."""
        return self.version is None or self.version >= (7,)


def parse_ffmpeg_version(text: str) -> tuple[int, ...] | None:
    """``ffmpeg version 6.1.1-3ubuntu5 ...`` -> (6, 1, 1); development builds -> None."""
    match = re.search(r"version\s+n?(\d+)(?:\.(\d+))?(?:\.(\d+))?", text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def _names(listing: str) -> frozenset[str]:
    """Names from ``ffmpeg -filters`` / ``-encoders`` output (second column of each row)."""
    names = set()
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[A-Z.|]{3,6}", parts[0]):
            names.add(parts[1])
    return frozenset(names)


@cache
def ffmpeg_info(ffmpeg: str) -> FfmpegInfo:
    def run(*args: str) -> str:
        result = subprocess.run(  # noqa: S603 - the path comes from PATH or the operator's setting
            [ffmpeg, "-hide_banner", *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return result.stdout + result.stderr

    return FfmpegInfo(
        version=parse_ffmpeg_version(run("-version")),
        filters=_names(run("-filters")),
        encoders=_names(run("-encoders")),
    )


def engine_problems(config: ToolConfig) -> dict[str, str | None]:
    """For each engine this worker knows: why it cannot run on this computer (None = ready)."""
    problems: dict[str, str | None] = {"mock": None}

    if not config.ffmpeg or not config.ffprobe:
        problems["ffmpeg"] = "FFmpeg not found (Windows: winget install Gyan.FFmpeg)"
    elif config.caption_font is None or not config.caption_font.is_file():
        problems["ffmpeg"] = "no caption font found; set ACCC_CAPTION_FONT to a .ttf file"
    else:
        try:
            missing = ffmpeg_info(config.ffmpeg).missing
        except (OSError, subprocess.SubprocessError) as error:
            missing = [f"ffmpeg did not answer ({error})"]
        problems["ffmpeg"] = (
            f"this FFmpeg build lacks {', '.join(missing)}; install a full build"
            if missing
            else None
        )

    python, model, voices = config.kokoro_python, config.kokoro_model, config.kokoro_voices
    if python is None or model is None or voices is None:
        problems["kokoro"] = "tools or models folder not set (start the worker with `accc worker`)"
    elif not python.is_file():
        problems["kokoro"] = "Kokoro environment not installed: run `uv run accc tools install`"
    elif not model.is_file() or not voices.is_file():
        problems["kokoro"] = "Kokoro model files missing: run `uv run accc tools install`"
    else:
        problems["kokoro"] = None
    return problems
