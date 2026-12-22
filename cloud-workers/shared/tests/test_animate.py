"""Milestone 5: animated episodes, characters over backgrounds (editing.animated-episode v1)."""

from __future__ import annotations

import json
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from accc_worker.animate import (
    CastError,
    CastUse,
    character_filter,
    character_height,
    episode_filtergraph,
    overlay_position,
    parse_cast,
    segment_starts,
    speech_intervals,
)
from accc_worker.handlers.ffmpeg import animated_episode
from accc_worker.narration import Timed
from accc_worker.render import RenderSettings
from accc_worker.tools import ToolConfig
from tests.test_local_tools import HAS_FFMPEG, context, mock_scene, timings_from_captions

LANDSCAPE = RenderSettings.from_params({"aspect": "landscape", "motion_amount": 0.05})
ORANGE, BLUE = (240, 140, 30), (40, 90, 200)


def png(path: Path, width: int, height: int, pixel) -> Path:  # type: ignore[no-untyped-def]
    """A PNG written with the standard library; ``pixel(x, y)`` gives RGBA."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(
        b"\x00" + b"".join(bytes(pixel(x, y)) for x in range(width)) for y in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows))
    path.write_bytes(data + chunk(b"IEND", b""))
    return path


def disc(path: Path) -> Path:
    """An orange disc on a transparent background: a stand-in character cut-out."""
    return png(
        path, 60, 100, lambda x, y: (*ORANGE, 255 if (x - 30) ** 2 + (y - 50) ** 2 < 28**2 else 0)
    )


# -- planning ---------------------------------------------------------------------------------


def test_the_cast_is_checked() -> None:
    cast = [[{"character": 0, "position": "left", "speaking": True}], [{"character": 1}]]
    uses = parse_cast(cast, scenes=2, characters=2)
    assert uses == [
        CastUse(scene=0, character=0, position="left", speaking=True),
        CastUse(scene=1, character=1),
    ]
    for bad, message in [
        ([[]], "lists 1 scenes"),
        ([[{"character": 5}], []], "no character picture 5"),
        ([[{"character": 0, "position": "top"}], []], "unknown position"),
        ([[{"character": 0}, {"character": 1}], []], "two characters stand centre"),
        ([[{"character": 0, "enter": "fly"}], []], "unknown entrance"),
        ([[{"character": 0, "scale": 3}], []], "scale must be"),
        (
            [[{"character": 0, "position": p} for p in ("left", "centre", "right", "left")], []],
            "at most 3",
        ),
    ]:
        with pytest.raises(CastError, match=message):
            parse_cast(bad, scenes=2, characters=2)


def test_characters_fit_the_frame() -> None:
    assert character_height(LANDSCAPE) == 668  # 62% of 1080, even
    vertical = RenderSettings.from_params({})
    assert character_height(vertical) == 806  # 42% of 1920
    assert character_height(vertical, scale=0.5) == 402


def test_speech_is_grouped_into_stretches() -> None:
    words = [Timed("a", 1.0, 1.2), Timed("b", 1.3, 1.5), Timed("c", 2.4, 2.6), Timed("d", 9.0, 9.2)]
    assert speech_intervals(words, start=0.8, end=5.0) == [(0.2, 0.7), (1.6, 1.8)]
    assert speech_intervals(words, start=1.4, end=2.5) == [(0.0, 0.1), (1.0, 1.1)]


def test_overlay_expressions_move_the_character() -> None:
    still = CastUse(scene=0, character=0, position="right")
    x, y = overlay_position(still, [], phase=0.5)
    assert x == "W*0.73-w/2" and y == "H*0.95-h+h*0.008*sin(2*PI*t/2.6+0.5)"
    talking = CastUse(scene=0, character=0, position="left", enter="slide", speaking=True)
    x, y = overlay_position(talking, [(0.2, 0.7), (1.6, 1.8)], phase=0)
    assert x.startswith("W*0.27-w/2+(-w-(W*0.27-w/2))*pow(max(0,1-t/0.45),2)")
    assert "abs(sin(PI*4.0*t))*min(1,between(t,0.2,0.7)+between(t,1.6,1.8))" in y
    _, popping = overlay_position(CastUse(scene=0, character=0, enter="pop"), [], phase=0)
    assert popping.endswith("+h*0.25*pow(max(0,1-t/0.45),2)")
    assert character_filter(CastUse(scene=0, character=0, enter="pop", flip=True), 668) == (
        "scale=-2:668:out_color_matrix=bt709:out_range=tv,format=yuva420p,hflip,"
        "fade=t=in:st=0:d=0.45:alpha=1"
    )


def test_the_graph_layers_each_scene() -> None:
    uses = [
        CastUse(scene=0, character=0, position="left", speaking=True),
        CastUse(scene=0, character=1, position="right"),
        CastUse(scene=1, character=1),
    ]
    graph = episode_filtergraph(
        [60, 90], uses, [[(0.1, 0.9)], [], []], LANDSCAPE, audio_index=5, total_seconds=5.0
    )
    assert "[2:v]scale=-2:668:out_color_matrix=bt709" in graph and "[4:v]" in graph
    assert "[b0l0][c0]overlay=" in graph and "[b0l1][c1]overlay=" in graph
    assert "[b1l0][c2]overlay=" in graph
    assert "[b0l2][b1l1]concat=n=2:v=1:a=0" in graph
    assert "zoompan=z='1+0.05*on/59'" in graph and "s=1920x1080" in graph
    assert "[5:a]aresample=48000,apad=whole_dur=5.000[aout]" in graph
    faded = episode_filtergraph(
        [60, 90], uses, [[], [], []], LANDSCAPE, 5, 5.0, transition="fade", grade="eq=contrast=1.1"
    )
    assert "xfade=transition=fade" in faded and "eq=contrast=1.1" in faded


def test_scene_clips_start_where_the_video_needs_them() -> None:
    assert segment_starts([30, 60, 30], LANDSCAPE, xfade=False) == [0.0, 1.0, 3.0]
    blended = segment_starts([30, 60, 30], LANDSCAPE, xfade=True)
    assert blended[0] == 0.0 and blended[1] < 1.0 < blended[2] < 3.0  # clips overlap at the cuts


# -- a real render ----------------------------------------------------------------------------


def frame_pixel(video: Path, seconds: float, x: int, y: int, width: int = 1920) -> tuple[int, ...]:
    command = ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(video)]
    command += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(command, capture_output=True, check=True).stdout
    offset = (y * width + x) * 3
    return tuple(raw[offset : offset + 3])


def near(colour: tuple[int, ...], target: tuple[int, int, int], tolerance: int = 8) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(colour, target, strict=True))


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with the filters a render needs is not installed"
)
def test_a_real_episode_puts_the_characters_on_screen(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    media = mock_scene(make_manifest, tmp_path, images=0)
    timings = timings_from_captions(media["captions"][0], tmp_path / "timings.json")
    words = json.loads(timings.read_text(encoding="utf-8"))["words"]
    backgrounds = [
        png(tmp_path / f"bg{i}.png", 64, 36, lambda x, y: (*BLUE, 255)) for i in range(2)
    ]
    characters = [disc(tmp_path / "pip.png"), disc(tmp_path / "mo.png")]
    ctx = context(
        make_manifest,
        tmp_path / "render",
        ToolConfig.from_environment(),
        key="editing.animated-episode",
        engine="ffmpeg",
        parameters={
            "aspect": "landscape",
            "quality": "draft",
            "scene_words": [3, len(words) - 3],
            "scene_cast": [
                [{"character": 0, "position": "left", "speaking": True}],
                [{"character": 1, "position": "right", "enter": "slide", "speaking": True}],
            ],
            "motion_amount": 0.05,
            "transition": "cut",
            "grade": "none",
            "caption_style": "none",
        },
        max_output_bytes=100 * 1024 * 1024,
    )
    ctx.inputs = {
        "backgrounds": backgrounds,
        "characters": characters,
        "narration": media["narration"],
        "captions": media["captions"],
        "timings": [timings],
    }
    files = {f.role: f for f in animated_episode(ctx)}
    report = json.loads(files["report"].path.read_text(encoding="utf-8"))
    assert report["passed"], report
    assert report["aspect"] == "landscape" and report["inputs"]["characters"] == 2
    assert [c["position"] for c in report["cast"]] == ["left", "right"]
    assert report["style"]["captions"] == "none"
    assert files["video"].metadata["width"] == 1920 and files["video"].metadata["height"] == 1080
    video = files["video"].path
    middle_of_disc = int(1080 * 0.95 - 668 / 2)
    first, second = report["scenes"][0], report["scenes"][1]
    early = first["starts_at"] + first["seconds"] / 2
    late = second["starts_at"] + second["seconds"] - 0.2  # after the slide-in has ended
    assert near(frame_pixel(video, early, int(1920 * 0.27), middle_of_disc), ORANGE)
    assert near(frame_pixel(video, early, int(1920 * 0.73), middle_of_disc), BLUE)  # nobody there
    assert near(frame_pixel(video, late, int(1920 * 0.73), middle_of_disc), ORANGE)
    assert near(frame_pixel(video, late, 960, 100), BLUE)  # the background around them


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with the filters a render needs is not installed"
)
def test_a_bad_cast_fails_clearly(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = context(
        make_manifest,
        tmp_path / "render",
        ToolConfig.from_environment(),
        key="editing.animated-episode",
        engine="ffmpeg",
        parameters={"scene_cast": [[{"character": 3}]]},
    )
    ctx.inputs = {
        "backgrounds": [png(tmp_path / "bg.png", 8, 8, lambda x, y: (*BLUE, 255))],
        "characters": [disc(tmp_path / "pip.png")],
        "narration": [tmp_path / "missing.wav"],
    }
    with pytest.raises(Exception, match="no character picture 3") as info:
        animated_episode(ctx)
    assert getattr(info.value, "code", "") == "invalid_cast"
