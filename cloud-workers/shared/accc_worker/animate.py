"""Planning an animated episode: characters placed over each scene's background (Milestone 5).

Pure functions (standard library only), so every rule is tested without FFmpeg; the
handler ``handlers/ffmpeg.py`` runs FFmpeg with what these build. The animation is the
low-compute kind that cut-out and "PNGtuber" animation use (ADR-035):

- each scene's background moves gently (a slow push or pan);
- the cast stand on it at left, centre or right, scaled to the frame;
- every character sways a little, out of step with the others, so no scene freezes;
- whoever is speaking bounces in time with their words (from the narration's timings);
- a character can enter by sliding in from its side, or by popping up as it fades in.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from accc_worker.narration import Timed
from accc_worker.render import HD_TAGS, TO_HD, RenderSettings, motion_filter, transition_plan

POSITIONS = {"left": 0.27, "centre": 0.5, "right": 0.73}
ENTRANCES = ("none", "slide", "pop")
MAX_CAST = 3
ENTER_SECONDS = 0.45
#: A character's height as a share of the frame's height, before its own scale.
HEIGHT_SHARE = {"landscape": 0.62, "vertical": 0.42}
FLOOR = 0.95  # where feet stand, as a share of the frame's height
BOUNCE = 0.035  # how high a speaking character bounces (share of its own height)
BOUNCE_RATE = 4.0  # bounces per second while speaking
SWAY = 0.008  # idle sway (share of its own height)
SWAY_SECONDS = 2.6
MERGE_GAP = 0.25  # words closer together than this count as one stretch of speech


class CastError(ValueError):
    pass


@dataclass(frozen=True)
class CastUse:
    """One character in one scene."""

    scene: int  # 0-based
    character: int  # index into the job's character pictures
    position: str = "centre"
    enter: str = "none"
    speaking: bool = False
    scale: float = 1.0
    flip: bool = False


def parse_cast(
    scene_cast: Sequence[Sequence[dict[str, Any]]], scenes: int, characters: int
) -> list[CastUse]:
    """The job's ``scene_cast`` (one list per scene), checked."""
    if len(scene_cast) != scenes:
        raise CastError(f"scene_cast lists {len(scene_cast)} scenes but {scenes} backgrounds")
    uses: list[CastUse] = []
    for scene, cast in enumerate(scene_cast):
        if len(cast) > MAX_CAST:
            raise CastError(f"scene {scene + 1} has {len(cast)} characters; at most {MAX_CAST}")
        taken: set[str] = set()
        for item in cast:
            use = CastUse(
                scene=scene,
                character=int(item["character"]),
                position=str(item.get("position", "centre")),
                enter=str(item.get("enter", "none")),
                speaking=bool(item.get("speaking", False)),
                scale=float(item.get("scale", 1.0)),
                flip=bool(item.get("flip", False)),
            )
            if not 0 <= use.character < characters:
                raise CastError(f"scene {scene + 1}: no character picture {use.character}")
            if use.position not in POSITIONS:
                raise CastError(f"scene {scene + 1}: unknown position '{use.position}'")
            if use.position in taken:
                raise CastError(f"scene {scene + 1}: two characters stand {use.position}")
            if use.enter not in ENTRANCES:
                raise CastError(f"scene {scene + 1}: unknown entrance '{use.enter}'")
            if not 0.4 <= use.scale <= 1.6:
                raise CastError(f"scene {scene + 1}: scale must be between 0.4 and 1.6")
            taken.add(use.position)
            uses.append(use)
    return uses


def character_height(settings: RenderSettings, scale: float = 1.0) -> int:
    """How tall a character is drawn (an even number of pixels)."""
    share = HEIGHT_SHARE["landscape" if settings.width > settings.height else "vertical"]
    return int(settings.height * share * scale) // 2 * 2


def speech_intervals(
    words: Sequence[Timed], start: float, end: float, merge_gap: float = MERGE_GAP
) -> list[tuple[float, float]]:
    """The stretches between ``start`` and ``end`` in which words are spoken, from ``start``."""
    spans: list[tuple[float, float]] = []
    for word in words:
        a, b = max(word.start, start), min(word.end, end)
        if b <= a:
            continue
        a, b = a - start, b - start
        if spans and a - spans[-1][1] < merge_gap:
            spans[-1] = (spans[-1][0], b)
        else:
            spans.append((a, b))
    return [(round(a, 3), round(b, 3)) for a, b in spans]


def overlay_position(
    use: CastUse, intervals: Sequence[tuple[float, float]], phase: float
) -> tuple[str, str]:
    """FFmpeg ``overlay`` expressions for x and y (W, H: the frame; w, h: the character)."""
    centre = POSITIONS[use.position]
    x = f"W*{centre}-w/2"
    ease = f"pow(max(0,1-t/{ENTER_SECONDS}),2)"
    if use.enter == "slide":
        side = "-w" if centre <= 0.5 else "W"
        x = f"{x}+({side}-(W*{centre}-w/2))*{ease}"
    y = f"H*{FLOOR}-h+h*{SWAY}*sin(2*PI*t/{SWAY_SECONDS}+{phase})"
    if intervals:
        talking = "+".join(f"between(t,{a},{b})" for a, b in intervals)
        y += f"-h*{BOUNCE}*abs(sin(PI*{BOUNCE_RATE}*t))*min(1,{talking})"
    if use.enter == "pop":
        y += f"+h*0.25*{ease}"
    return x, y


def character_filter(use: CastUse, height: int) -> str:
    """How a character's picture is prepared: scaled, mirrored, faded in."""
    parts = [f"scale=-2:{height}:{TO_HD}", "format=yuva420p"]
    if use.flip:
        parts.append("hflip")
    if use.enter == "pop":
        parts.append(f"fade=t=in:st=0:d={ENTER_SECONDS}:alpha=1")
    return ",".join(parts)


def segment_starts(frames: Sequence[int], settings: RenderSettings, xfade: bool) -> list[float]:
    """Where each scene's own clip starts in the finished video, in seconds."""
    if xfade:
        _, offsets, _ = transition_plan(frames, settings.fps, settings.transition_seconds)
        return [0.0, *(o / settings.fps for o in offsets)]
    starts, elapsed = [], 0
    for n in frames:
        starts.append(elapsed / settings.fps)
        elapsed += n
    return starts


def segment_lengths(frames: Sequence[int], settings: RenderSettings, xfade: bool) -> list[int]:
    """Frames in each scene's own clip (longer than the scene when transitions overlap)."""
    if xfade:
        return transition_plan(frames, settings.fps, settings.transition_seconds)[0]
    return list(frames)


def episode_filtergraph(
    frames: Sequence[int],
    uses: Sequence[CastUse],
    speech: Sequence[Sequence[tuple[float, float]]],
    settings: RenderSettings,
    audio_index: int,
    total_seconds: float,
    *,
    caption_filters: Sequence[str] = (),
    transition: str | None = None,
    grade: str = "",
) -> str:
    """The ``-filter_complex`` graph of an episode; outputs [vout] and [aout].

    Inputs: one background per scene (0..n-1), then one picture per cast use (n..), then
    the sound. ``speech[k]`` is when use ``k`` speaks, from the start of its scene's clip.
    """
    count = len(frames)
    lengths = segment_lengths(frames, settings, transition is not None)
    parts = [
        f"[{i}:v]{motion_filter(i, n, settings)},format=yuv420p[b{i}l0]"
        for i, n in enumerate(lengths)
    ]
    layers = [0] * count
    for k, use in enumerate(uses):
        i, layer = use.scene, layers[use.scene]
        x, y = overlay_position(use, speech[k], phase=round(1.7 * k, 3))
        parts.append(
            f"[{count + k}:v]{character_filter(use, character_height(settings, use.scale))}[c{k}]"
        )
        parts.append(
            f"[b{i}l{layer}][c{k}]overlay=x='{x}':y='{y}':eval=frame:shortest=1[b{i}l{layer + 1}]"
        )
        layers[i] += 1
    scenes = [f"b{i}l{layers[i]}" for i in range(count)]
    if transition is not None and count > 1:
        _, offsets, overlap = transition_plan(frames, settings.fps, settings.transition_seconds)
        current = scenes[0]
        for k, offset in enumerate(offsets, start=1):
            parts.append(
                f"[{current}][{scenes[k]}]xfade=transition={transition}"
                f":duration={overlap / settings.fps:.4f}:offset={offset / settings.fps:.4f}[x{k}]"
            )
            current = f"x{k}"
        picture = f"[{current}]null"
    else:
        picture = "".join(f"[{s}]" for s in scenes) + f"concat=n={count}:v=1:a=0"
    chain = [picture, *([grade] if grade else []), *caption_filters, "format=yuv420p", HD_TAGS]
    parts.append(",".join(chain) + "[vout]")
    sound = f"aresample=48000,apad=whole_dur={total_seconds:.3f}"
    parts.append(f"[{audio_index}:a]{sound}[aout]")
    return ";\n".join(parts) + "\n"
