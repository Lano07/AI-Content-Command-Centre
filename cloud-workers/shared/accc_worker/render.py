"""Planning a vertical Short: scene timing, motion, captions, loudness and validation.

Pure functions (standard library only), so every rule is tested without FFmpeg. The
handler in ``handlers/ffmpeg.py`` runs FFmpeg with what these functions build.

The picture: each image fills the 1080x1920 frame (scaled to cover, then cropped),
shows for an equal share of the narration, and moves slowly (zoom in, zoom out, pan
right, pan left, in turn). A scene can play a video clip instead (version 4). Captions
are drawn in white with a black outline. The sound is the narration, normalised to the
target loudness (YouTube plays at -14 LUFS).

Colour: pictures are RGB, video is YUV, and players assume the HD formula (BT.709) for a
video this size. FFmpeg converts with the older SD formula (BT.601) unless told otherwise,
which turned reds brighter and greens darker; every conversion here names BT.709.

Loudness: speech has sharp peaks, so simply turning it up would clip, and FFmpeg's
``loudnorm`` falls short of the target on short clips. Instead the handler raises the
level by the measured shortfall and limits the peaks, measures again, and corrects the
gain until the result is within 0.3 LU of the target (usually one or two passes).
"""

from __future__ import annotations

import json
import re
import struct
from collections.abc import Mapping, Sequence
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
#: Average glyph width of a bold sans font, as a share of the font size (for line fitting).
GLYPH_WIDTH = 0.58
SAFE_WIDTH = 0.9  # captions stay within the middle 90% of the frame


@dataclass(frozen=True)
class RenderSettings:
    fps: int = 30
    motion: str = "ken_burns"  # or "still"
    quality: str = "standard"
    caption_size: int = 72
    caption_position: str = "lower"  # or "middle", or "upper" (above animated characters)
    loudness: float = -14.0
    max_duration: float = 60.0
    end_padding: float = 0.5
    # Version 2: narration words per image (scene timing) and the music bed.
    scene_words: tuple[int, ...] = ()
    music_volume: float = -18.0  # dB relative to the narration's loudness
    music_ducking: bool = True
    # Version 3: style. The defaults keep versions 1 and 2 as they were.
    caption_style: str = "classic"  # or "pop": the spoken word lights up
    caption_highlight: str = "#FFE500"
    caption_uppercase: bool = False
    scene_motions: tuple[str, ...] = ()
    transition: str = "cut"  # cut | fade | dip | slide | zoom
    transition_seconds: float = 0.3
    grade: str = "none"  # none | cinematic | warm | cool | vivid
    whoosh: bool = False
    whoosh_volume: float = -20.0  # dB relative to the narration's loudness
    # Milestone 5: the frame (vertical 1080x1920 or landscape 1920x1080) and how far the
    # camera moves over a picture (zoom amount; gentler under animated characters).
    width: int = WIDTH
    height: int = HEIGHT
    motion_amount: float = 0.15
    # Version 4: which clip each scene plays instead of its picture (1 = the first clip
    # input, 0 = the picture; scenes past the end of the list use their picture).
    scene_clips: tuple[int, ...] = ()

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
            caption_style=str(params.get("caption_style", "classic")),
            caption_highlight=str(params.get("caption_highlight", "#FFE500")),
            caption_uppercase=bool(params.get("caption_uppercase", False)),
            scene_motions=tuple(str(m) for m in params.get("scene_motions") or ()),
            transition=str(params.get("transition", "cut")),
            transition_seconds=float(params.get("transition_seconds", 0.3)),
            grade=str(params.get("grade", "none")),
            whoosh=bool(params.get("whoosh", False)),
            whoosh_volume=float(params.get("whoosh_volume_db", -20.0)),
            width=HEIGHT if params.get("aspect") == "landscape" else WIDTH,
            height=WIDTH if params.get("aspect") == "landscape" else HEIGHT,
            motion_amount=float(params.get("motion_amount", 0.15)),
            scene_clips=tuple(int(n) for n in params.get("scene_clips") or ()),
        )


# -- colour --------------------------------------------------------------------------------

#: ``scale`` options that turn pictures into video with the HD colour formula.
TO_HD = "out_color_matrix=bt709:out_range=tv"
#: Written on the finished picture, so every player reads the colours the same way.
HD_TAGS = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"


def _in_rgb(filters: str) -> str:
    """Filters that work on RGB, with both conversions around them in the HD formula."""
    return (
        f"scale=in_color_matrix=bt709:in_range=tv,format=gbrp,{filters},"
        f"scale={TO_HD},format=yuv420p"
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
    """Mix the narration (input 0) with a looped music bed (input 1) into [mix] (version 2)."""
    return mix_filtergraph(
        total_seconds, music_gain=gain_db, ducking=ducking, fade_seconds=fade_seconds
    )


#: Camera moves a storyboard scene can ask for (version 3); "auto" takes the next in turn.
SCENE_MOTIONS = (
    "auto",
    "push_in",
    "pull_out",
    "pan_left",
    "pan_right",
    "pan_up",
    "pan_down",
    "still",
)
_AUTO = ("push_in", "pull_out", "pan_right", "pan_left")


def scene_motion(index: int, settings: RenderSettings) -> str:
    """The camera move for image ``index``: the scene's own choice, else the next in turn."""
    if settings.motion == "still":
        return "still"
    chosen = settings.scene_motions[index] if index < len(settings.scene_motions) else "auto"
    if chosen not in SCENE_MOTIONS or chosen == "auto":
        return _AUTO[index % len(_AUTO)]
    return chosen


def _number(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".")


def motion_filter(index: int, frames: int, settings: RenderSettings) -> str:
    """The filter chain for image ``index``: fill the frame, then move."""
    fps = settings.fps
    width, height = settings.width, settings.height
    kind = scene_motion(index, settings)
    if kind == "still":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:{TO_HD},"
            f"crop={width}:{height},zoompan=z=1:d={frames}:s={width}x{height}:fps={fps},"
            "setsar=1"
        )
    # Work at twice the size so the slow movement does not judder at whole-pixel steps.
    w2, h2 = width * 2, height * 2
    span = max(frames - 1, 1)
    amount = settings.motion_amount
    zoom, pan_zoom = _number(1 + amount), _number(1 + amount * 0.8)
    centre_x, centre_y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if kind == "push_in":
        z, x, y = f"1+{_number(amount)}*on/{span}", centre_x, centre_y
    elif kind == "pull_out":
        z, x, y = f"{zoom}-{_number(amount)}*on/{span}", centre_x, centre_y
    elif kind == "pan_right":
        z, x, y = pan_zoom, f"(iw-iw/zoom)*on/{span}", centre_y
    elif kind == "pan_left":
        z, x, y = pan_zoom, f"(iw-iw/zoom)*(1-on/{span})", centre_y
    elif kind == "pan_down":
        z, x, y = pan_zoom, centre_x, f"(ih-ih/zoom)*on/{span}"
    else:  # pan_up
        z, x, y = pan_zoom, centre_x, f"(ih-ih/zoom)*(1-on/{span})"
    return (
        f"scale={w2}:{h2}:force_original_aspect_ratio=increase:{TO_HD},crop={w2}:{h2},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={width}x{height}:fps={fps},setsar=1"
    )


# -- clips (version 4) ---------------------------------------------------------------------

#: A clip shorter than its scene plays slower, by at most this factor; after that its last
#: frame holds until the scene ends.
SLOWEST = 1.5


@dataclass(frozen=True)
class Clip:
    """A scene's video clip, as ffprobe described it."""

    seconds: float
    #: Its own colour formula ("bt709", "smpte170m", ...); None when the file does not say.
    colour: str | None = None


class ClipError(ValueError):
    pass


def clips_by_scene(scene_clips: Sequence[int], scenes: int, clips: int) -> dict[int, int]:
    """The job's ``scene_clips``, checked: scene index -> index into the clip inputs."""
    if len(scene_clips) > scenes:
        raise ClipError(f"scene_clips lists {len(scene_clips)} scenes but there are {scenes}")
    for scene, number in enumerate(scene_clips, start=1):
        if not 0 <= number <= clips:
            raise ClipError(f"scene {scene} asks for clip {number}, but {clips} were given")
    return {scene: number - 1 for scene, number in enumerate(scene_clips) if number}


def clip_timing(frames: int, clip_seconds: float, fps: int) -> tuple[float, float]:
    """How a clip fills ``frames`` frames: how much slower it plays (1 = as it is) and for
    how many seconds its last frame holds. A longer clip simply stops with its scene."""
    needed = frames / fps
    if clip_seconds >= needed or clip_seconds <= 0:
        return 1.0, 0.0
    slower = min(SLOWEST, needed / clip_seconds)
    return slower, max(0.0, needed - clip_seconds * slower)


def clip_filter(frames: int, clip: Clip, settings: RenderSettings) -> str:
    """The filter chain for a scene's clip: exactly ``frames`` frames that fill the frame."""
    slower, _ = clip_timing(frames, clip.seconds, settings.fps)
    width, height = settings.width, settings.height
    pace = "PTS-STARTPTS" if slower == 1 else f"{slower:.5f}*(PTS-STARTPTS)"
    read_as = "auto" if clip.colour else "bt709"  # an untagged HD clip means BT.709
    return (
        f"setpts={pace},fps={settings.fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos"
        f":in_color_matrix={read_as}:{TO_HD},crop={width}:{height},"
        f"tpad=stop=-1:stop_mode=clone,trim=end_frame={frames},setsar=1"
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
    usable = settings.width * SAFE_WIDTH
    centre = {"lower": "h*0.72", "upper": "h*0.16"}.get(settings.caption_position, "h*0.5")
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
    *,
    transition: str | None = None,
    grade: str = "",
    ass_file: str | None = None,
    clips: Mapping[int, Clip] | None = None,
) -> str:
    """The complete ``-filter_complex`` graph; outputs are labelled [vout] and [aout].

    ``transition`` is an FFmpeg ``xfade`` name (None: hard cuts); ``grade`` a filter chain
    from ``GRADES``; ``ass_file`` styled captions (otherwise ``captions`` are drawn as text);
    ``clips`` the scenes whose input is a video clip rather than a picture.
    """
    moving = clips or {}
    lengths, offsets, overlap = (
        transition_plan(frames, settings.fps, settings.transition_seconds)
        if transition
        else (list(frames), [], 0)
    )
    parts = [
        f"[{i}:v]"
        + (clip_filter(n, moving[i], settings) if i in moving else motion_filter(i, n, settings))
        + f",format=yuv420p[v{i}]"
        for i, n in enumerate(lengths)
    ]
    if overlap:
        current = "v0"
        for k, offset in enumerate(offsets, start=1):
            duration, at = overlap / settings.fps, offset / settings.fps
            parts.append(
                f"[{current}][v{k}]xfade=transition={transition}:duration={duration:.4f}"
                f":offset={at:.4f}[x{k}]"
            )
            current = f"x{k}"
        picture = f"[{current}]null"
    else:
        joined = "".join(f"[v{i}]" for i in range(len(frames)))
        picture = f"{joined}concat=n={len(frames)}:v=1:a=0"
    if ass_file:
        texts = [f"ass={ass_file}:fontsdir=."]
    else:
        texts = [
            caption_filter(line, f"cap_{i:03d}.txt", "font.ttf") for i, line in enumerate(captions)
        ]
    chain = [picture, *([grade] if grade else []), *texts, "format=yuv420p", HD_TAGS]
    parts.append(",".join(chain) + "[vout]")
    sound = f"aresample=48000,apad=whole_dur={total_seconds:.3f}"
    parts.append(f"[{audio_index}:a]{sound}[aout]")
    return ";\n".join(parts) + "\n"


# -- version 3: transitions, grade, styled captions, sound effects -------------------------

#: Transition names a job may ask for, and the FFmpeg ``xfade`` transition behind each.
TRANSITIONS: dict[str, str | None] = {
    "cut": None,
    "fade": "fade",
    "dip": "fadeblack",
    "slide": "smoothleft",
    "zoom": "zoomin",
}

#: Colour grades: one consistent look per channel. Captions are drawn after the grade.
GRADES: dict[str, str] = {
    "none": "",
    # Teal shadows, warm highlights, a little contrast, a soft vignette and fine grain.
    "cinematic": (
        "eq=contrast=1.08:saturation=1.06:gamma=0.97,"
        + _in_rgb("colorbalance=rs=-0.05:bs=0.06:rh=0.06:bh=-0.05")
        + ",vignette=angle=PI/5,noise=alls=3:allf=t"
    ),
    "warm": (
        "eq=contrast=1.04:saturation=1.08,"
        + _in_rgb("colorbalance=rm=0.06:bm=-0.05")
        + ",vignette=angle=PI/6"
    ),
    "cool": (
        "eq=contrast=1.04:saturation=1.02,"
        + _in_rgb("colorbalance=rm=-0.04:bm=0.06")
        + ",vignette=angle=PI/6"
    ),
    "vivid": "eq=contrast=1.07:saturation=1.25",
}
GRADE_FILTERS = ("eq", "colorbalance", "vignette", "noise")


def transition_plan(
    frames: Sequence[int], fps: int, seconds: float
) -> tuple[list[int], list[int], int]:
    """Clip lengths, ``xfade`` offsets and the overlap, all in frames.

    Each transition is centred on its cut, so every scene still becomes fully visible
    exactly where the narration's timing put it, and the video keeps its length. Returns
    no overlap (hard cuts) when a scene is too short to blend.
    """
    if len(frames) < 2:
        return list(frames), [], 0
    overlap = min(round(seconds * fps), min(frames) - 1)
    overlap -= overlap % 2
    if overlap < 2:
        return list(frames), [], 0
    half = overlap // 2
    lengths = [n + overlap for n in frames]
    lengths[0] = frames[0] + half
    lengths[-1] = frames[-1] + half
    offsets, elapsed = [], 0
    for n in frames[:-1]:
        elapsed += n
        offsets.append(elapsed - half)
    return lengths, offsets, overlap


def font_family(data: bytes) -> str | None:
    """The family name inside a TrueType/OpenType font file (for styled captions)."""
    try:
        if data[:4] == b"ttcf":
            return None
        (tables,) = struct.unpack(">H", data[4:6])
        for i in range(tables):
            tag, _, offset, _ = struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i])
            if tag != b"name":
                continue
            _, count, strings = struct.unpack(">HHH", data[offset : offset + 6])
            found: dict[tuple[int, int], str] = {}
            for r in range(count):
                start = offset + 6 + 12 * r
                platform, _, language, name_id, length, at = struct.unpack(
                    ">HHHHHH", data[start : start + 12]
                )
                if name_id != 1:
                    continue
                raw = data[offset + strings + at : offset + strings + at + length]
                if platform in (0, 3):
                    found[(platform, language)] = raw.decode("utf-16-be", "ignore")
                elif platform == 1:
                    found[(platform, language)] = raw.decode("mac_roman", "ignore")
            for key in ((3, 0x409), *found):
                if key in found and found[key].strip():
                    return found[key].strip()
    except (struct.error, IndexError):
        return None
    return None


def caption_words(cues: Sequence[Timed], words: Sequence[Timed] | None) -> list[list[Timed]]:
    """Each caption's words with their times: from the narration's word timings when they
    line up one to one, otherwise spread evenly over the caption."""
    groups = [cue.text.split() for cue in cues]
    use = words is not None and len(words) == sum(len(group) for group in groups)
    result: list[list[Timed]] = []
    index = 0
    for cue, group in zip(cues, groups, strict=True):
        if use and words is not None:
            timed = [
                Timed(text, words[index + i].start, words[index + i].end)
                for i, text in enumerate(group)
            ]
            index += len(group)
        else:
            step = (cue.end - cue.start) / max(1, len(group))
            timed = [
                Timed(text, cue.start + i * step, cue.start + (i + 1) * step)
                for i, text in enumerate(group)
            ]
        result.append(timed)
    return result


def _ass_time(seconds: float) -> str:
    centis = max(0, round(seconds * 100))
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, cs = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _ass_colour(hex_colour: str) -> str:
    """'#RRGGBB' -> ASS '&H00BBGGRR&' (yellow if the value cannot be read)."""
    value = hex_colour.strip().lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
        value = "FFE500"
    r, g, b = value[0:2], value[2:4], value[4:6]
    return f"&H00{b}{g}{r}&".upper()


def _ass_text(word: str) -> str:
    return word.replace("\\", "/").replace("{", "(").replace("}", ")")


def ass_captions(groups: Sequence[Sequence[Timed]], settings: RenderSettings, family: str) -> str:
    """A styled subtitle file (ASS): bold outlined captions in which the spoken word lights up.

    One event per word: the caption stays on screen while its words change colour in
    turn, so the highlight follows the voice.
    """
    size = settings.caption_size
    outline = max(3, size // 11)
    if settings.caption_position == "lower":
        alignment, margin = 2, int(settings.height * 0.22)
    elif settings.caption_position == "upper":
        alignment, margin = 8, int(settings.height * 0.07)
    else:
        alignment, margin = 5, 0
    highlight = _ass_colour(settings.caption_highlight)
    max_chars = max(4, int(settings.width * SAFE_WIDTH / (GLYPH_WIDTH * size)))
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {settings.width}",
        f"PlayResY: {settings.height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Pop,{family},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,"
        f"100,100,0,0,1,{outline},{max(2, outline // 2)},{alignment},60,60,{margin},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for group in groups:
        if not group:
            continue
        texts = [word.text.upper() if settings.caption_uppercase else word.text for word in group]
        rows = wrap_caption(" ".join(texts), max_chars)
        breaks = {len(rows[0].split()) - 1} if len(rows) > 1 else set()
        for i, word in enumerate(group):
            end = group[i + 1].start if i + 1 < len(group) else word.end
            pieces = []
            for j, text in enumerate(texts):
                piece = _ass_text(text)
                if j == i:
                    piece = f"{{\\1c{highlight}}}{piece}{{\\1c&H00FFFFFF&}}"
                pieces.append(piece + ("\\N" if j in breaks else " "))
            line = "".join(pieces).rstrip()
            lines.append(
                f"Dialogue: 0,{_ass_time(word.start)},{_ass_time(max(end, word.start + 0.05))},"
                f"Pop,,0,0,0,,{line}"
            )
    return "\n".join(lines) + "\n"


def mix_filtergraph(
    total_seconds: float,
    *,
    music_gain: float | None = None,
    ducking: bool = True,
    whoosh_gain: float | None = None,
    whoosh_times: Sequence[float] = (),
    fade_seconds: float = 1.5,
) -> str:
    """Mix the narration (input 0) with a looped music bed and/or a sound effect at each
    scene change into [mix]. Inputs after the narration: the music (if any), then the
    effect (if any). Everything becomes 48 kHz stereo first."""
    common = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    parts = [f"[0:a]{common},apad=whole_dur={total_seconds:.3f}[voice]"]
    voice, beds, index = "voice", [], 1
    if music_gain is not None:
        fade_out_start = max(0.0, total_seconds - 2 * fade_seconds)
        parts.append(
            f"[{index}:a]{common},atrim=0:{total_seconds:.3f},asetpts=N/SR/TB,"
            f"volume={music_gain:.2f}dB,afade=t=in:d={fade_seconds},"
            f"afade=t=out:st={fade_out_start:.3f}:d={2 * fade_seconds}[bed]"
        )
        index += 1
        if ducking:
            parts += [
                "[voice]asplit=2[say][key]",
                "[bed][key]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[ducked]",
            ]
            voice, beds = "say", ["ducked"]
        else:
            beds = ["bed"]
    if whoosh_gain is not None and whoosh_times:
        outputs = "".join(f"[w{i}]" for i in range(len(whoosh_times)))
        parts.append(
            f"[{index}:a]{common},volume={whoosh_gain:.2f}dB,asplit={len(whoosh_times)}{outputs}"
        )
        for i, at in enumerate(whoosh_times):
            ms = max(0, round(at * 1000))
            parts.append(f"[w{i}]adelay={ms}|{ms}[d{i}]")
            beds.append(f"d{i}")
    labels = "".join(f"[{label}]" for label in [voice, *beds])
    parts.append(f"{labels}amix=inputs={1 + len(beds)}:duration=first:normalize=0[mix]")
    return ";\n".join(parts) + "\n"


#: The sound effect at each scene change: a short burst of filtered pink noise (made by
#: FFmpeg on the spot, so there is no licence to check). It peaks about here:
WHOOSH_PEAK_SECONDS = 0.3
WHOOSH_FILTER = (
    "anoisesrc=color=pink:duration=0.7:sample_rate=48000:amplitude=0.6,"
    "highpass=f=350,lowpass=f=4500,afade=t=in:st=0:d=0.28:curve=exp,"
    "afade=t=out:st=0.3:d=0.4:curve=exp,aformat=channel_layouts=stereo"
)


def whoosh_times(cuts: Sequence[float]) -> list[float]:
    """When each scene change's effect starts, so that it peaks on the cut."""
    return [round(max(0.0, cut - WHOOSH_PEAK_SECONDS), 3) for cut in cuts[1:]]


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
    expected = f"{settings.width}x{settings.height}"
    check("resolution", resolution == expected, expected, resolution)
    check("pixel format", video.get("pix_fmt") == "yuv420p", "yuv420p", video.get("pix_fmt"))
    check("colour", video.get("color_space") == "bt709", "bt709", video.get("color_space"))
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
