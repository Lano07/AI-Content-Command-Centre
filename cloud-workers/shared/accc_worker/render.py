"""Planning a vertical Short: scene timing, motion, captions, loudness and validation.

Pure functions (standard library only), so every rule is tested without FFmpeg. The
handler in ``handlers/ffmpeg.py`` runs FFmpeg with what these functions build.

The picture: each image fills the 1080x1920 frame (scaled to cover, then cropped),
shows for an equal share of the narration, and moves slowly (zoom in, zoom out, pan
right, pan left, in turn). Captions are drawn in white with a black outline. The
sound is the narration, normalised to the target loudness (YouTube plays at -14 LUFS).

Loudness: speech has sharp peaks, so simply turning it up would clip, and FFmpeg's
``loudnorm`` falls short of the target on short clips. Instead the handler raises the
level by the measured shortfall and limits the peaks, measures again, and corrects the
gain until the result is within 0.3 LU of the target (usually one or two passes).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from accc_worker.narration import Timed

WIDTH, HEIGHT = 1080, 1920
TRUE_PEAK = -1.5
LOUDNESS_RANGE = 11
#: The limiter's ceiling (linear), half a dB under the true-peak target to leave room for
#: the peaks AAC encoding adds.
LIMIT = 10 ** ((TRUE_PEAK - 0.5) / 20)
QUALITY = {  # name -> (x264 preset, CRF): lower CRF is better quality and bigger files
    "draft": ("ultrafast", 28),
    "standard": ("veryfast", 21),
    "high": ("medium", 18),
}
MOTIONS = ("zoom_in", "zoom_out", "pan_right", "pan_left")
#: Average glyph width of a bold sans font, as a share of the font size (for line fitting).
GLYPH_WIDTH = 0.58
SAFE_WIDTH = 0.9  # captions stay within the middle 90% of the frame


@dataclass(frozen=True)
class RenderSettings:
    fps: int = 30
    motion: str = "ken_burns"  # or "still"
    quality: str = "standard"
    caption_size: int = 72
    caption_position: str = "lower"  # or "middle"
    loudness: float = -14.0
    max_duration: float = 60.0
    end_padding: float = 0.5
    # Version 2: narration words per image (scene timing) and the music bed.
    scene_words: tuple[int, ...] = ()
    music_volume: float = -18.0  # dB relative to the narration's loudness
    music_ducking: bool = True

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> RenderSettings:
        return cls(
            fps=int(params.get("fps", 30)),
            motion=str(params.get("motion", "ken_burns")),
            quality=str(params.get("quality", "standard")),
            caption_size=int(params.get("caption_size", 72)),
            caption_position=str(params.get("caption_position", "lower")),
            loudness=float(params.get("loudness_lufs", -14.0)),
            max_duration=float(params.get("max_duration_seconds", 60)),
            end_padding=float(params.get("end_padding_seconds", 0.5)),
            scene_words=tuple(int(n) for n in params.get("scene_words") or ()),
            music_volume=float(params.get("music_volume_db", -18.0)),
            music_ducking=bool(params.get("music_ducking", True)),
        )


# -- scenes ------------------------------------------------------------------------------


def scene_frames(total_seconds: float, fps: int, count: int) -> list[int]:
    """Frames per image: equal shares that add up exactly to the video's length."""
    total = max(count, round(total_seconds * fps))
    base, extra = divmod(total, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


#: A new scene's image appears up to this long before its first word is spoken.
SCENE_LEAD_SECONDS = 0.25


class SceneTimingError(ValueError):
    pass


def scene_cuts(scene_words: Sequence[int], words: Sequence[dict[str, Any]]) -> list[float]:
    """When each scene's image appears, from the narration's word timings.

    ``scene_words`` says how many narration words each image covers, in order (a storyboard
    reuses the script's exact words). The first image starts at 0. Each next image appears
    as its first word begins, a little earlier when there is a pause before it, and never
    before the previous scene's last word has ended.
    """
    if not scene_words or any(n < 1 for n in scene_words):
        raise SceneTimingError("every scene needs at least one word")
    if sum(scene_words) != len(words):
        raise SceneTimingError(
            f"the scenes cover {sum(scene_words)} words but the narration has {len(words)}"
        )
    cuts = [0.0]
    index = 0
    for count in scene_words[:-1]:
        index += count
        previous_end = float(words[index - 1]["end"])
        next_start = float(words[index]["start"])
        cuts.append(max(previous_end, next_start - SCENE_LEAD_SECONDS))
    return cuts


def timed_scene_frames(cuts: Sequence[float], total_seconds: float, fps: int) -> list[int]:
    """Frames per image so that image ``i`` appears at ``cuts[i]``; they add up exactly."""
    total = max(len(cuts), round(total_seconds * fps))
    marks = [min(round(cut * fps), total) for cut in cuts] + [total]
    frames: list[int] = []
    for start, end in pairwise(marks):
        frames.append(max(1, end - start))
    # Rounding (or a scene squeezed to one frame) may have shifted the total: fix it on the
    # longest scene, where a frame or two is invisible.
    longest = frames.index(max(frames))
    frames[longest] += total - sum(frames)
    return frames


def music_filtergraph(
    total_seconds: float, gain_db: float, ducking: bool, fade_seconds: float = 1.5
) -> str:
    """Mix the narration (input 0) with a looped music bed (input 1) into [mix].

    The music is turned to ``gain_db``, faded in and out, and (``ducking``) pushed down
    further while the narration speaks. Both streams become 48 kHz stereo first.
    """
    fade_out_start = max(0.0, total_seconds - 2 * fade_seconds)
    common = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    parts = [
        f"[0:a]{common},apad=whole_dur={total_seconds:.3f}[voice]",
        f"[1:a]{common},atrim=0:{total_seconds:.3f},asetpts=N/SR/TB,volume={gain_db:.2f}dB,"
        f"afade=t=in:d={fade_seconds},afade=t=out:st={fade_out_start:.3f}:d={2 * fade_seconds}"
        "[bed]",
    ]
    if ducking:
        parts += [
            "[voice]asplit=2[say][key]",
            "[bed][key]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[ducked]",
            "[say][ducked]amix=inputs=2:duration=first:normalize=0[mix]",
        ]
    else:
        parts.append("[voice][bed]amix=inputs=2:duration=first:normalize=0[mix]")
    return ";\n".join(parts) + "\n"


def motion_filter(index: int, frames: int, settings: RenderSettings) -> str:
    """The filter chain for image ``index``: fill the frame, then move."""
    fps = settings.fps
    if settings.motion == "still":
        return (
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},zoompan=z=1:d={frames}:s={WIDTH}x{HEIGHT}:fps={fps},"
            "setsar=1"
        )
    # Work at twice the size so the slow movement does not judder at whole-pixel steps.
    w2, h2 = WIDTH * 2, HEIGHT * 2
    span = max(frames - 1, 1)
    centre_x, centre_y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    kind = MOTIONS[index % len(MOTIONS)]
    if kind == "zoom_in":
        z, x, y = f"1+0.15*on/{span}", centre_x, centre_y
    elif kind == "zoom_out":
        z, x, y = f"1.15-0.15*on/{span}", centre_x, centre_y
    elif kind == "pan_right":
        z, x, y = "1.12", f"(iw-iw/zoom)*on/{span}", centre_y
    else:
        z, x, y = "1.12", f"(iw-iw/zoom)*(1-on/{span})", centre_y
    return (
        f"scale={w2}:{h2}:force_original_aspect_ratio=increase,crop={w2}:{h2},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={WIDTH}x{HEIGHT}:fps={fps},setsar=1"
    )


# -- captions ------------------------------------------------------------------------------


def wrap_caption(text: str, max_chars: int) -> list[str]:
    """One line if it fits, otherwise two lines split at the space nearest the middle."""
    text = " ".join(text.split())
    if len(text) <= max_chars or " " not in text:
        return [text]
    middle = len(text) / 2
    spaces = [i for i, char in enumerate(text) if char == " "]
    cut = min(spaces, key=lambda i: abs(i - middle))
    return [text[:cut], text[cut + 1 :]]


@dataclass(frozen=True)
class CaptionLine:
    text: str
    start: float
    end: float
    size: int
    y: str  # FFmpeg expression for the top of the line


def layout_captions(cues: Sequence[Timed], settings: RenderSettings) -> list[CaptionLine]:
    """Turn caption cues into positioned lines that fit the frame."""
    lines: list[CaptionLine] = []
    usable = WIDTH * SAFE_WIDTH
    centre = "h*0.72" if settings.caption_position == "lower" else "h*0.5"
    for cue in cues:
        size = settings.caption_size
        max_chars = max(4, int(usable / (GLYPH_WIDTH * size)))
        rows = wrap_caption(cue.text, max_chars)
        longest = max(len(row) for row in rows)
        if longest > max_chars:  # one very long word: shrink to fit
            size = max(24, int(usable / (GLYPH_WIDTH * longest)))
        step = int(size * 1.2)
        top = -step * len(rows) / 2
        for n, row in enumerate(rows):
            offset = int(top + n * step)
            lines.append(CaptionLine(row, cue.start, cue.end, size, f"{centre}{offset:+d}"))
    return lines


def caption_filter(line: CaptionLine, textfile: str, fontfile: str) -> str:
    border = max(2, line.size // 12)
    return (
        f"drawtext=fontfile={fontfile}:textfile={textfile}:expansion=none:"
        f"fontsize={line.size}:fontcolor=white:borderw={border}:bordercolor=black@0.9:"
        f"shadowcolor=black@0.6:shadowx=3:shadowy=3:x=(w-text_w)/2:y={line.y}:"
        f"enable='between(t,{line.start:.3f},{line.end:.3f})'"
    )


# -- the whole graph -------------------------------------------------------------------------


@dataclass(frozen=True)
class Loudness:
    """What FFmpeg's loudnorm measured on a first pass."""

    input_i: float
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float


def level_filter(gain_db: float) -> str:
    """Raise (or lower) the level by ``gain_db`` and keep the peaks under the ceiling."""
    return (
        f"aresample=48000,volume={gain_db:.2f}dB,"
        f"alimiter=limit={LIMIT:.4f}:attack=5:release=50:level=false"
    )


def measure_filter(target: float) -> str:
    return f"loudnorm=I={target}:TP={TRUE_PEAK}:LRA={LOUDNESS_RANGE}:print_format=json"


def parse_loudnorm(output: str) -> Loudness | None:
    """Read loudnorm's JSON report from FFmpeg's output; None for silence or no report."""
    reports = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", output)
    if not reports:
        return None
    data = json.loads(reports[-1])  # the last report, if FFmpeg printed several
    try:
        values = Loudness(
            float(data["input_i"]),
            float(data["input_tp"]),
            float(data["input_lra"]),
            float(data["input_thresh"]),
            float(data["target_offset"]),
        )
    except (KeyError, ValueError):
        return None
    if values.input_i < -70 or values.input_i != values.input_i:  # silence, or -inf/nan
        return None
    return values


def build_filtergraph(
    frames: Sequence[int],
    captions: Sequence[CaptionLine],
    settings: RenderSettings,
    audio_index: int,
    total_seconds: float,
) -> str:
    """The complete ``-filter_complex`` graph; outputs are labelled [vout] and [aout]."""
    parts = [f"[{i}:v]{motion_filter(i, n, settings)}[v{i}]" for i, n in enumerate(frames)]
    joined = "".join(f"[v{i}]" for i in range(len(frames)))
    picture = f"{joined}concat=n={len(frames)}:v=1:a=0"
    texts = [
        caption_filter(line, f"cap_{i:03d}.txt", "font.ttf") for i, line in enumerate(captions)
    ]
    parts.append(",".join([picture, *texts, "format=yuv420p"]) + "[vout]")
    sound = f"aresample=48000,apad=whole_dur={total_seconds:.3f}"
    parts.append(f"[{audio_index}:a]{sound}[aout]")
    return ";\n".join(parts) + "\n"


# -- validation ------------------------------------------------------------------------------


def _rate(text: str | None) -> float:
    if not text or "/" not in text:
        return 0.0
    num, den = text.split("/", 1)
    return float(num) / float(den) if float(den) else 0.0


def validate_export(
    probe: dict[str, Any],
    loudness: Loudness | None,
    *,
    settings: RenderSettings,
    expected_seconds: float,
    max_bytes: int,
) -> dict[str, Any]:
    """Check a rendered MP4 against what a Short needs. Returns the report (``passed``)."""
    streams = probe.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = probe.get("format", {})
    duration = float(fmt.get("duration") or 0)
    size = int(fmt.get("size") or 0)
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, expected: object, actual: object) -> None:
        checks.append(
            {"name": name, "passed": bool(passed), "expected": expected, "actual": actual}
        )

    check("video codec", video.get("codec_name") == "h264", "h264", video.get("codec_name"))
    resolution = f"{video.get('width')}x{video.get('height')}"
    check("resolution", resolution == f"{WIDTH}x{HEIGHT}", f"{WIDTH}x{HEIGHT}", resolution)
    check("pixel format", video.get("pix_fmt") == "yuv420p", "yuv420p", video.get("pix_fmt"))
    check("frame rate", abs(fps - settings.fps) < 0.01, settings.fps, round(fps, 3))
    check("audio codec", audio.get("codec_name") == "aac", "aac", audio.get("codec_name"))
    rate = int(audio.get("sample_rate") or 0)
    check("audio sample rate", rate == 48000, 48000, rate)
    check(
        "duration",
        abs(duration - expected_seconds) <= 0.25,
        round(expected_seconds, 2),
        round(duration, 2),
    )
    check(
        "maximum duration",
        duration <= settings.max_duration + 0.05,
        settings.max_duration,
        round(duration, 2),
    )
    check("file size", 0 < size <= max_bytes, f"<= {max_bytes} bytes", size)
    if loudness is None:
        check("loudness", False, f"{settings.loudness} LUFS", "no audio level measured")
    else:
        check(
            "loudness",
            abs(loudness.input_i - settings.loudness) <= 1.0,
            f"{settings.loudness} LUFS (+/- 1)",
            f"{loudness.input_i} LUFS",
        )
        check(
            "true peak",
            loudness.input_tp <= TRUE_PEAK + 0.5,
            f"<= {TRUE_PEAK + 0.5} dBTP",
            f"{loudness.input_tp} dBTP",
        )
    return {
        "passed": all(c["passed"] for c in checks),
        "checks": checks,
        "video": {"duration_seconds": round(duration, 3), "size_bytes": size, "fps": round(fps, 3)},
        "settings": {
            "fps": settings.fps,
            "motion": settings.motion,
            "quality": settings.quality,
            "loudness_lufs": settings.loudness,
            "max_duration_seconds": settings.max_duration,
        },
    }
