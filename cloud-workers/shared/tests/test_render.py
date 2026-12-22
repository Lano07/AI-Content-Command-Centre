"""Render planning and tool detection (pure functions; no FFmpeg needed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from accc_worker.cli import ready_engines
from accc_worker.narration import Timed
from accc_worker.render import (
    LIMIT,
    RenderSettings,
    build_filtergraph,
    caption_filter,
    layout_captions,
    level_filter,
    motion_filter,
    parse_loudnorm,
    scene_frames,
    validate_export,
    wrap_caption,
)
from accc_worker.tools import (
    FfmpegInfo,
    ToolConfig,
    _names,
    engine_problems,
    parse_ffmpeg_version,
)

LOUDNORM_OUTPUT = """
[Parsed_loudnorm_0 @ 0x55]
{
	"input_i" : "-22.71",
	"input_tp" : "-4.36",
	"input_lra" : "1.10",
	"input_thresh" : "-32.98",
	"output_i" : "-14.65",
	"output_tp" : "-1.50",
	"output_lra" : "1.00",
	"output_thresh" : "-24.89",
	"normalization_type" : "dynamic",
	"target_offset" : "0.65"
}
"""


def test_scene_frames_add_up_exactly() -> None:
    frames = scene_frames(9.43, 30, 4)
    assert sum(frames) == round(9.43 * 30)
    assert max(frames) - min(frames) <= 1
    assert scene_frames(0.01, 30, 3) == [1, 1, 1]  # every image gets at least one frame


def test_motion_cycles_through_zooms_and_pans() -> None:
    settings = RenderSettings()
    chains = [motion_filter(i, 90, settings) for i in range(5)]
    assert "1+0.15*on/89" in chains[0]  # zoom in
    assert "1.15-0.15*on/89" in chains[1]  # zoom out
    assert "(iw-iw/zoom)*on/89" in chains[2]  # pan right
    assert "(iw-iw/zoom)*(1-on/89)" in chains[3]  # pan left
    assert chains[4] == chains[0]
    assert all("d=90:s=1080x1920:fps=30" in c and "scale=2160:3840" in c for c in chains)
    still = motion_filter(0, 90, RenderSettings(motion="still"))
    assert "zoompan=z=1:" in still and "scale=1080:1920" in still


def test_captions_wrap_and_shrink_to_fit() -> None:
    assert wrap_caption("short line", 20) == ["short line"]
    assert wrap_caption("a much longer caption line here", 20) == [
        "a much longer",
        "caption line here",
    ]
    lines = layout_captions(
        [
            Timed("a much longer caption line here", 1.0, 2.0),
            Timed("Supercalifragilisticexpialidocious", 2, 3),
        ],
        RenderSettings(caption_size=72),
    )
    assert [line.text for line in lines] == [
        "a much longer",
        "caption line here",
        "Supercalifragilisticexpialidocious",
    ]
    assert lines[0].y == "h*0.72-86" and lines[1].y == "h*0.72+0"  # two rows around the centre
    assert lines[2].size < 72  # one long word is shrunk to fit the frame
    middle = layout_captions([Timed("hi", 0, 1)], RenderSettings(caption_position="middle"))
    assert middle[0].y.startswith("h*0.5")
    text = caption_filter(lines[0], "cap_000.txt", "font.ttf")
    assert "textfile=cap_000.txt" in text and "fontfile=font.ttf" in text
    assert "expansion=none" in text and "enable='between(t,1.000,2.000)'" in text


def test_the_filter_graph_joins_everything() -> None:
    settings = RenderSettings()
    lines = layout_captions([Timed("Hello", 0.0, 1.0)], settings)
    graph = build_filtergraph([30, 31], lines, settings, audio_index=2, total_seconds=2.03)
    assert graph.count("zoompan=") == 2
    assert "[v0][v1]concat=n=2:v=1:a=0,drawtext=" in graph
    assert graph.rstrip().endswith("[aout]")
    assert "[2:a]aresample=48000,apad=whole_dur=2.030[aout]" in graph
    assert "format=yuv420p,setparams=range=tv" in graph and "colorspace=bt709[vout]" in graph


def test_level_filter_limits_the_peaks() -> None:
    chain = level_filter(8.714)
    assert "volume=8.71dB" in chain and f"limit={LIMIT:.4f}" in chain and "level=false" in chain
    assert 0.79 < LIMIT < 0.8  # -2 dBFS


def test_loudnorm_reports_are_read() -> None:
    loud = parse_loudnorm("noise before\n" + LOUDNORM_OUTPUT)
    assert loud is not None
    assert (loud.input_i, loud.input_tp, loud.target_offset) == (-22.71, -4.36, 0.65)
    assert parse_loudnorm(LOUDNORM_OUTPUT.replace('"-22.71"', '"-inf"')) is None  # silence
    assert parse_loudnorm("no report at all") is None


def probe(**changes: Any) -> dict[str, Any]:
    video = {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1080,
        "height": 1920,
        "pix_fmt": "yuv420p",
        "color_space": "bt709",
        "avg_frame_rate": "30/1",
    }
    audio = {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"}
    data = {"streams": [video, audio], "format": {"duration": "9.433", "size": "500000"}}
    for key, value in changes.items():
        target, _, field = key.partition("__")
        {"video": video, "audio": audio, "format": data["format"]}[target][field] = value
    return data


def test_a_good_export_passes_every_check() -> None:
    loud = parse_loudnorm(
        LOUDNORM_OUTPUT.replace('"-22.71"', '"-14.2"').replace('"-4.36"', '"-1.8"')
    )
    report = validate_export(
        probe(), loud, settings=RenderSettings(), expected_seconds=9.43, max_bytes=10**6
    )
    assert report["passed"], report
    assert len(report["checks"]) == 12


def test_a_bad_export_names_its_problems() -> None:
    loud = parse_loudnorm(LOUDNORM_OUTPUT)  # -22.71 LUFS: far too quiet
    bad = probe(
        video__width=720,
        video__avg_frame_rate="25/1",
        video__color_space="smpte170m",
        audio__codec_name="mp3",
        format__duration="70",
    )
    report = validate_export(
        bad, loud, settings=RenderSettings(), expected_seconds=9.43, max_bytes=10**6
    )
    failed = {c["name"] for c in report["checks"] if not c["passed"]}
    assert failed == {
        "resolution",
        "colour",
        "frame rate",
        "audio codec",
        "duration",
        "maximum duration",
        "loudness",
    }
    silent = validate_export(
        probe(), None, settings=RenderSettings(), expected_seconds=9.43, max_bytes=10**6
    )
    assert not silent["passed"]


def test_ffmpeg_versions_and_capabilities_are_read() -> None:
    assert parse_ffmpeg_version("ffmpeg version 6.1.1-3ubuntu5 Copyright") == (6, 1, 1)
    assert parse_ffmpeg_version("ffmpeg version 9.1-full_build-www.gyan.dev") == (9, 1)
    assert parse_ffmpeg_version("ffmpeg version N-118000-gabcdef") is None
    listing = " T.C drawtext          V->V       Draw text\n ... zoompan  V->V  Zoom\n"
    assert _names(listing) >= {"drawtext", "zoompan"}
    # FFmpeg 9 prints two flag characters for filters (found on a 9.1 full build).
    ffmpeg9 = " T. drawtext          V->V       Draw text\n .. concat  N->N  Concatenate\n"
    assert _names(ffmpeg9) >= {"drawtext", "concat"}
    encoders = " V....D libx264              libx264 H.264\n A....D aac   AAC\n"
    assert _names(encoders) >= {"libx264", "aac"}
    old = FfmpegInfo((6, 1), frozenset({"drawtext"}), frozenset({"aac"}))
    assert not old.reads_options_from_files
    assert "filter zoompan" in old.missing and "encoder libx264" in old.missing
    assert FfmpegInfo((7, 0), frozenset(), frozenset()).reads_options_from_files
    assert FfmpegInfo(None, frozenset(), frozenset()).reads_options_from_files  # dev build


def test_engines_report_what_is_missing(tmp_path: Path) -> None:
    nothing = ToolConfig()
    problems = engine_problems(nothing)
    assert problems["mock"] is None
    assert "FFmpeg not found" in str(problems["ffmpeg"])
    assert "not set" in str(problems["kokoro"])
    tools, models = tmp_path / "tools", tmp_path / "models"
    config = ToolConfig(tools_dir=tools, models_dir=models)
    assert "not installed" in str(engine_problems(config)["kokoro"])
    assert config.kokoro_python is not None
    config.kokoro_python.parent.mkdir(parents=True)
    config.kokoro_python.write_text("")
    assert "model files missing" in str(engine_problems(config)["kokoro"])
    for path in (config.kokoro_model, config.kokoro_voices):
        assert path is not None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    assert engine_problems(config)["kokoro"] is None
    ready, skipped = ready_engines(None, config)
    assert ready == ["kokoro", "mock"]
    assert set(skipped) == {"ffmpeg", "diffusers"}
    assert ready_engines(["mock", "comfyui"], config) == (["mock"], {"comfyui": "unknown engine"})


def test_tool_locations_come_from_the_environment(tmp_path: Path) -> None:
    font = tmp_path / "font.ttf"
    font.write_bytes(b"x")
    config = ToolConfig.from_environment(
        {
            "ACCC_FFMPEG": "/opt/ffmpeg",
            "ACCC_FFPROBE": "/opt/ffprobe",
            "ACCC_TOOLS_DIR": str(tmp_path / "tools"),
            "ACCC_MODELS_DIR": str(tmp_path / "models"),
            "ACCC_CAPTION_FONT": str(font),
        }
    )
    assert (config.ffmpeg, config.ffprobe, config.caption_font) == (
        "/opt/ffmpeg",
        "/opt/ffprobe",
        font,
    )
    assert config.kokoro_model == (tmp_path / "models" / "kokoro" / "kokoro-v1.0.onnx").resolve()


@pytest.mark.parametrize("quality", ["draft", "standard", "high"])
def test_settings_are_read_from_parameters(quality: str) -> None:
    settings = RenderSettings.from_params({"quality": quality, "fps": 24, "loudness_lufs": -16})
    assert (settings.quality, settings.fps, settings.loudness) == (quality, 24, -16.0)


# -- version 2: scene timing and music ------------------------------------------------------


def timed_words(*spans: tuple[float, float]) -> list[dict[str, Any]]:
    return [{"text": f"w{i}", "start": a, "end": b} for i, (a, b) in enumerate(spans)]


def test_scenes_start_on_their_first_word() -> None:
    from accc_worker.render import SCENE_LEAD_SECONDS, SceneTimingError, scene_cuts

    words = timed_words((0.1, 0.4), (0.5, 0.9), (1.6, 2.0), (2.05, 2.4), (2.45, 3.0))
    # A pause before scene 2: its image appears a little before its first word.
    assert scene_cuts([2, 3], words) == [0.0, 1.6 - SCENE_LEAD_SECONDS]
    # No pause (a scene starting mid-sentence): never before the previous word ends.
    assert scene_cuts([3, 1, 1], words) == [0.0, 2.0, 2.4]
    with pytest.raises(SceneTimingError, match="cover 4 words but the narration has 5"):
        scene_cuts([2, 2], words)
    with pytest.raises(SceneTimingError):
        scene_cuts([5, 0], words)


def test_timed_frames_add_up_to_the_video() -> None:
    from accc_worker.render import timed_scene_frames

    assert timed_scene_frames([0.0, 1.0, 2.5], 4.0, 30) == [30, 45, 45]
    frames = timed_scene_frames([0.0, 1.01, 1.02], 3.333, 30)
    assert sum(frames) == 100 and min(frames) >= 1


def test_music_mix_graph() -> None:
    from accc_worker.render import music_filtergraph

    graph = music_filtergraph(20.0, -21.5, ducking=True)
    assert "volume=-21.50dB" in graph and "sidechaincompress" in graph
    assert "afade=t=out:st=17.000:d=3.0" in graph and graph.rstrip().endswith("[mix]")
    plain = music_filtergraph(20.0, -21.5, ducking=False)
    assert "sidechaincompress" not in plain and "[voice][bed]amix" in plain


def test_version_1_jobs_keep_equal_shares() -> None:
    settings = RenderSettings.from_params({})
    assert settings.scene_words == () and settings.music_volume == -18.0
    v2 = RenderSettings.from_params({"scene_words": [3, 4], "music_ducking": False})
    assert v2.scene_words == (3, 4) and not v2.music_ducking


# -- version 3: style --------------------------------------------------------------------------


def test_transitions_keep_every_cut_in_place() -> None:
    from accc_worker.render import transition_plan

    lengths, offsets, overlap = transition_plan([60, 45, 90], fps=30, seconds=0.3)
    assert overlap == 8  # 0.3 s at 30 fps, made even so it centres on the cut
    assert offsets == [60 - 4, 105 - 4]  # each blend is centred on its cut
    assert lengths == [64, 53, 94]
    # The chain of blends ends exactly at the video's length.
    end = offsets[-1] + lengths[-1]
    assert end == 60 + 45 + 90
    assert transition_plan([60], 30, 0.3) == ([60], [], 0)
    assert transition_plan([60, 2, 60], 30, 0.3)[2] == 0  # a scene too short to blend: cuts


def test_scene_motions_follow_the_storyboard() -> None:
    from accc_worker.render import scene_motion

    chosen = RenderSettings.from_params({"scene_motions": ["pan_up", "auto", "still", "bogus"]})
    assert [scene_motion(i, chosen) for i in range(5)] == [
        "pan_up",
        "pull_out",
        "still",
        "pan_left",
        "push_in",
    ]
    assert scene_motion(0, RenderSettings(motion="still")) == "still"
    assert "ih-ih/zoom" in motion_filter(0, 90, chosen)  # vertical pan


def test_font_family_is_read_from_the_font_file() -> None:
    from accc_worker.render import font_family

    dejavu = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    if dejavu.is_file():
        assert font_family(dejavu.read_bytes()) == "DejaVu Sans"
    assert font_family(b"not a font") is None
    assert font_family(b"ttcf" + bytes(100)) is None


def test_pop_captions_light_up_the_spoken_word() -> None:
    from accc_worker.render import ass_captions, caption_words

    cues = [Timed("Octopus blood is", 0.0, 1.2), Timed("blue", 1.2, 1.6)]
    words = [
        Timed(w, s, e)
        for w, s, e in [
            ("Octopus", 0.0, 0.5),
            ("blood", 0.5, 0.8),
            ("is", 0.8, 1.1),
            ("blue", 1.2, 1.6),
        ]
    ]
    groups = caption_words(cues, words)
    assert [w.start for w in groups[0]] == [0.0, 0.5, 0.8]  # the narration's own timing
    even = caption_words(cues, words[:2])  # timings do not line up: spread evenly
    assert [round(w.start, 2) for w in even[0]] == [0.0, 0.4, 0.8]

    settings = RenderSettings.from_params(
        {"caption_style": "pop", "caption_highlight": "#FF0000", "caption_uppercase": True}
    )
    document = ass_captions(groups, settings, "DejaVu Sans")
    assert "Style: Pop,DejaVu Sans,72," in document
    events = [line for line in document.splitlines() if line.startswith("Dialogue:")]
    assert len(events) == 4  # one per word
    assert events[0].startswith("Dialogue: 0,0:00:00.00,0:00:00.50,Pop")
    assert "{\\1c&H000000FF&}OCTOPUS{\\1c&H00FFFFFF&} BLOOD IS" in events[0]
    assert "{\\1c&H000000FF&}BLOOD" in events[1]
    # Braces in a word cannot start an ASS override.
    odd = ass_captions([[Timed("{x}", 0, 1)]], settings, "F")
    assert "{X}" not in odd and "(X)" in odd


def test_sound_mix_with_scene_change_effects() -> None:
    from accc_worker.render import mix_filtergraph, whoosh_times

    assert whoosh_times([0.0, 5.0, 9.1]) == [4.7, 8.8]
    graph = mix_filtergraph(20.0, whoosh_gain=-6.5, whoosh_times=[4.7, 8.8])
    assert "volume=-6.50dB,asplit=2[w0][w1]" in graph
    assert "[w1]adelay=8800|8800[d1]" in graph
    assert "[voice][d0][d1]amix=inputs=3" in graph
    both = mix_filtergraph(20.0, music_gain=-20, ducking=True, whoosh_gain=-6, whoosh_times=[4.7])
    assert "[2:a]" in both and "[say][ducked][d0]amix=inputs=3" in both


def test_version_3_graph_blends_grades_and_styles_captions() -> None:
    from accc_worker.render import GRADES, build_filtergraph

    settings = RenderSettings.from_params({"transition_seconds": 0.3})
    graph = build_filtergraph(
        [60, 45, 90], [], settings, 3, 6.5, transition="fade",
        grade=GRADES["cinematic"], ass_file="captions.ass",
    )  # fmt: skip
    assert graph.count("xfade=transition=fade") == 2
    assert ":offset=1.8667[x1]" in graph  # (60 - 4) / 30
    assert "colorbalance=" in graph and "ass=captions.ass:fontsdir=." in graph
    assert graph.index("colorbalance=") < graph.index("ass=")  # captions stay ungraded
    plain = build_filtergraph([60, 45], [], settings, 2, 3.5)
    assert "concat=n=2" in plain and "xfade" not in plain


# -- version 4: moving clips, and colours that stay as they were drawn ------------------------


def test_every_conversion_names_the_hd_colour_formula() -> None:
    from accc_worker.render import GRADES

    for motion in ("push_in", "pan_up", "still"):
        chain = motion_filter(0, 90, RenderSettings(scene_motions=(motion,)))
        assert "out_color_matrix=bt709:out_range=tv" in chain
    for name in ("cinematic", "warm", "cool"):  # colorbalance works on RGB: there and back
        before, _, after = GRADES[name].partition("colorbalance=")
        assert "in_color_matrix=bt709" in before and "out_color_matrix=bt709" in after


def test_scenes_choose_their_clips() -> None:
    from accc_worker.render import ClipError, clips_by_scene

    settings = RenderSettings.from_params({"scene_clips": [2, 0, 1]})
    assert settings.scene_clips == (2, 0, 1)
    assert clips_by_scene(settings.scene_clips, scenes=4, clips=2) == {0: 1, 2: 0}
    assert clips_by_scene((), scenes=4, clips=0) == {}
    with pytest.raises(ClipError, match="scene 2 asks for clip 3, but 2 were given"):
        clips_by_scene([1, 3], scenes=2, clips=2)
    with pytest.raises(ClipError, match="lists 3 scenes but there are 2"):
        clips_by_scene([0, 0, 0], scenes=2, clips=0)


def test_a_clip_fills_its_scene_exactly() -> None:
    from accc_worker.render import Clip, clip_filter, clip_timing

    assert clip_timing(90, 5.0, 30) == (1.0, 0.0)  # longer than the scene: it just stops
    slower, held = clip_timing(90, 2.5, 30)
    assert slower == pytest.approx(1.2) and held == pytest.approx(0)
    slower, held = clip_timing(90, 1.0, 30)  # far too short: slow, then hold the last frame
    assert slower == 1.5 and held == pytest.approx(1.5)
    chain = clip_filter(90, Clip(2.5), RenderSettings())
    assert chain.startswith("setpts=1.20000*(PTS-STARTPTS),fps=30,scale=1080:1920:")
    assert "crop=1080:1920,tpad=stop=-1:stop_mode=clone,trim=end_frame=90,setsar=1" in chain
    assert "in_color_matrix=bt709" in chain  # a clip that names no colours is read as HD
    assert "in_color_matrix=auto" in clip_filter(90, Clip(5, "smpte170m"), RenderSettings())


def test_a_version_4_graph_mixes_clips_and_pictures() -> None:
    from accc_worker.render import Clip

    graph = build_filtergraph(
        [60, 45, 90], [], RenderSettings(), 3, 6.5, transition="fade", clips={1: Clip(4.0)}
    )
    lines = graph.splitlines()
    assert "zoompan=" in lines[0] and "zoompan=" in lines[2]
    assert lines[1].startswith("[1:v]setpts=PTS-STARTPTS,fps=30") and "zoompan" not in lines[1]
    assert "trim=end_frame=53" in lines[1]  # its 45 frames, and the blends on both sides
    assert graph.count("xfade=transition=fade") == 2
