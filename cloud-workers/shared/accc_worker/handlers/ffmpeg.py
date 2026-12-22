"""Vertical Short renderer (engine ``ffmpeg``): images + narration + captions -> MP4.

Steps: measure the narration's length and loudness, render with FFmpeg (camera moves
over the pictures, or a scene's own video clip; burned-in captions, normalised sound),
then check the result with ffprobe and a second loudness measurement. A video that fails
a check is not returned: the job fails with the list of failed checks, so a broken export
never reaches review.
"""

from __future__ import annotations

import json
from pathlib import Path

from accc_worker.animate import (
    CastError,
    CastUse,
    episode_filtergraph,
    parse_cast,
    segment_lengths,
    segment_starts,
    speech_intervals,
)
from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError
from accc_worker.narration import Timed, parse_srt
from accc_worker.process import run_tool
from accc_worker.protocol import ProducedFile
from accc_worker.render import (
    GRADE_FILTERS,
    GRADES,
    QUALITY,
    TRANSITIONS,
    WHOOSH_FILTER,
    Clip,
    ClipError,
    Loudness,
    RenderSettings,
    ass_captions,
    build_filtergraph,
    caption_filter,
    caption_words,
    clip_timing,
    clips_by_scene,
    font_family,
    layout_captions,
    level_filter,
    measure_filter,
    mix_filtergraph,
    parse_loudnorm,
    scene_cuts,
    scene_frames,
    scene_motion,
    timed_scene_frames,
    transition_plan,
    validate_export,
    whoosh_times,
)
from accc_worker.tools import ffmpeg_info


def probe(ctx: JobContext, ffprobe: str, path: Path, *entries: str) -> dict:
    """What ffprobe says about a media file."""
    lines: list[str] = []
    args = [ffprobe, "-v", "error", "-print_format", "json", *entries, str(path)]
    run_tool(ctx, args, cwd=ctx.workdir, label="ffprobe", on_line=lines.append)
    try:
        return json.loads("\n".join(lines) or "{}")
    except json.JSONDecodeError:
        raise FatalJobError(f"ffprobe could not read {path.name}", code="probe_failed") from None


def _measure(ctx: JobContext, ffmpeg: str, path: Path, target: float, label: str):  # type: ignore[no-untyped-def]
    args = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-vn",
        "-af",
        measure_filter(target),
        "-f",
        "null",
        "-",
    ]
    result = run_tool(ctx, args, cwd=ctx.workdir, label=label)
    return parse_loudnorm(result.stderr_tail)


def _level(
    ctx: JobContext, ffmpeg: str, source: Path, target: float
) -> tuple[Path, Loudness | None]:
    """Bring the narration to the target loudness (see accc_worker.render)."""
    measured = _measure(ctx, ffmpeg, source, target, "loudness")
    if measured is None:
        ctx.log("loudness: the narration is silent or cannot be measured; left as it is")
        return source, None
    output = ctx.workdir / "narration_level.wav"
    gain = target - measured.input_i
    for attempt in range(1, 4):
        args = [ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-y", "-i", str(source),
                "-af", level_filter(gain), "-c:a", "pcm_s16le", output.name]  # fmt: skip
        run_tool(ctx, args, cwd=ctx.workdir, label="level")
        measured = _measure(ctx, ffmpeg, output, target, "loudness")
        if measured is None:
            break
        ctx.log(f"loudness pass {attempt}: gain {gain:+.2f} dB -> {measured.input_i} LUFS")
        if abs(measured.input_i - target) <= 0.3:
            break
        gain += target - measured.input_i
    return output, measured


#: Filters the music bed needs, on top of the ones every render needs.
MUSIC_FILTERS = ("afade", "aformat", "amix", "atrim", "sidechaincompress")
#: Filters the scene-change sound needs.
WHOOSH_FILTERS = ("anoisesrc", "highpass", "lowpass", "afade", "adelay", "asplit", "amix")


def _scene_plan(
    ctx: JobContext,
    settings: RenderSettings,
    images: list[Path],
    timings: Path | None,
    total: float,
) -> tuple[list[int], list[float]]:
    """Frames per image: from the narration's word timings when the job says which image
    covers which words (version 2), otherwise equal shares."""
    if not settings.scene_words:
        frames = scene_frames(total, settings.fps, len(images))
        cuts, elapsed = [], 0
        for n in frames:
            cuts.append(elapsed / settings.fps)
            elapsed += n
        return frames, cuts
    if timings is None:
        raise FatalJobError(
            "scene_words needs the narration's timings file as an input", code="missing_inputs"
        )
    if len(settings.scene_words) != len(images):
        raise FatalJobError(
            f"scene_words lists {len(settings.scene_words)} scenes but {len(images)} images "
            "were given",
            code="scene_timing_mismatch",
        )
    try:
        words = json.loads(timings.read_text(encoding="utf-8"))["words"]
        cuts = scene_cuts(settings.scene_words, words)
    except (ValueError, KeyError, TypeError) as error:
        raise FatalJobError(f"scene timing: {error}", code="scene_timing_mismatch") from None
    ctx.log("scenes start at " + ", ".join(f"{cut:.2f}s" for cut in cuts))
    return timed_scene_frames(cuts, total, settings.fps), cuts


def _scene_clips(
    ctx: JobContext, ffprobe: str, settings: RenderSettings, scenes: int, files: list[Path]
) -> dict[int, tuple[Path, Clip]]:
    """The clip each scene plays instead of its picture (version 4): scene index -> clip."""
    try:
        chosen = clips_by_scene(settings.scene_clips, scenes, len(files))
    except ClipError as error:
        raise FatalJobError(f"scene_clips: {error}", code="invalid_clips") from None
    found: dict[int, tuple[Path, Clip]] = {}
    for scene, index in chosen.items():
        path = files[index]
        facts = probe(ctx, ffprobe, path, "-select_streams", "v:0", "-show_entries",
                      "format=duration:stream=duration,color_space")  # fmt: skip
        stream = (facts.get("streams") or [{}])[0]
        seconds = float(stream.get("duration") or facts.get("format", {}).get("duration") or 0)
        if seconds <= 0:
            raise FatalJobError(f"scene {scene + 1}: the clip has no picture", code="invalid_clips")
        colour = stream.get("color_space")
        found[scene] = (path, Clip(seconds, None if colour in (None, "unknown") else colour))
    return found


def _make_whoosh(ctx: JobContext, ffmpeg: str) -> Path:
    """The scene-change sound effect, made by FFmpeg from filtered noise (no licence)."""
    output = ctx.workdir / "whoosh.wav"
    args = [ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-y",
            "-filter_complex", f"{WHOOSH_FILTER}[w]", "-map", "[w]",
            "-c:a", "pcm_s16le", output.name]  # fmt: skip
    run_tool(ctx, args, cwd=ctx.workdir, label="whoosh")
    return output


def _mix_sound(
    ctx: JobContext,
    ffmpeg: str,
    narration: Path,
    music: Path | None,
    whoosh_at: list[float],
    total: float,
    settings: RenderSettings,
) -> tuple[Path, dict[str, object]]:
    """Lay the music (``music_volume`` dB below the voice) and the scene-change effects
    (``whoosh_volume`` dB below) under the narration. Levels are measured, so every track
    sits at the same place whatever its own loudness."""
    voice = _measure(ctx, ffmpeg, narration, settings.loudness, "narration loudness")
    if voice is None:
        raise FatalJobError(
            "the narration is silent or cannot be measured", code="invalid_narration"
        )
    inputs = ["-i", str(narration)]
    report: dict[str, object] = {}
    music_gain = whoosh_gain = None
    if music is not None:
        bed = _measure(ctx, ffmpeg, music, settings.loudness, "music loudness")
        if bed is None:
            raise FatalJobError("the music is silent or cannot be measured", code="invalid_music")
        music_gain = voice.input_i + settings.music_volume - bed.input_i
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        ctx.log(
            f"music: {bed.input_i} LUFS, gain {music_gain:+.1f} dB "
            f"({settings.music_volume:+.0f} dB under the voice), ducking {settings.music_ducking}"
        )
        report["music"] = {
            "loudness_lufs": bed.input_i,
            "gain_db": round(music_gain, 2),
            "relative_db": settings.music_volume,
            "ducking": settings.music_ducking,
        }
    if whoosh_at:
        effect = _make_whoosh(ctx, ffmpeg)
        measured = _measure(ctx, ffmpeg, effect, settings.loudness, "effect loudness")
        level = measured.input_i if measured is not None else -20.0
        whoosh_gain = voice.input_i + settings.whoosh_volume - level
        inputs += ["-i", effect.name]
        report["whoosh"] = {
            "count": len(whoosh_at),
            "relative_db": settings.whoosh_volume,
            "gain_db": round(whoosh_gain, 2),
        }
    (ctx.workdir / "mix.txt").write_text(
        mix_filtergraph(
            total,
            music_gain=music_gain,
            ducking=settings.music_ducking,
            whoosh_gain=whoosh_gain,
            whoosh_times=whoosh_at,
        ),
        encoding="utf-8",
    )
    info = ffmpeg_info(ffmpeg)
    script = ["-/filter_complex"] if info.reads_options_from_files else ["-filter_complex_script"]
    output = ctx.workdir / "mix.wav"
    args = [ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-y", *inputs,
            *script, "mix.txt", "-map", "[mix]", "-t", f"{total:.3f}",
            "-c:a", "pcm_s16le", output.name]  # fmt: skip
    run_tool(ctx, args, cwd=ctx.workdir, label="mix")
    return output, report


def _timing_words(timings: Path | None) -> list[Timed] | None:
    if timings is None:
        return None
    try:
        words = json.loads(timings.read_text(encoding="utf-8"))["words"]
        return [Timed(str(w["text"]), float(w["start"]), float(w["end"])) for w in words]
    except (ValueError, KeyError, TypeError):
        return None


def _style(
    ctx: JobContext,
    settings: RenderSettings,
    available: frozenset[str],
    family: str | None,
    images: int,
) -> dict[str, object]:
    """What the job asked for, less what this FFmpeg build cannot do (logged, not fatal)."""
    transition = TRANSITIONS.get(settings.transition)
    if transition and "xfade" not in available:
        ctx.log("style: this FFmpeg build has no xfade filter; using hard cuts")
        transition = None
    grade = GRADES.get(settings.grade, "")
    if grade and any(f not in available for f in GRADE_FILTERS):
        ctx.log("style: this FFmpeg build lacks a colour filter; no grade")
        grade = ""
    pop = settings.caption_style == "pop"
    if pop and ("ass" not in available or family is None):
        ctx.log("style: no libass (or no font family name); using classic captions")
        pop = False
    whoosh = settings.whoosh and images > 1
    if whoosh and any(f not in available for f in WHOOSH_FILTERS):
        ctx.log("style: this FFmpeg build lacks a filter for scene-change sounds; none added")
        whoosh = False
    return {
        "captions": "pop" if pop else "classic",
        "transition": settings.transition if transition else "cut",
        "xfade": transition,
        "grade": settings.grade if grade else "none",
        "grade_filter": grade,
        "whoosh": whoosh,
    }


def vertical_short(ctx: JobContext) -> list[ProducedFile]:
    """``editing.vertical-short``: pictures, narration and captions into a checked Short."""
    return _render(ctx, episode=False)


def animated_episode(ctx: JobContext) -> list[ProducedFile]:
    """``editing.animated-episode`` (Milestone 5): characters over backgrounds, animated."""
    return _render(ctx, episode=True)


def _scene_words(
    settings: RenderSettings, words: list[Timed], cuts: list[float], total: float
) -> list[list[Timed]]:
    """The words of each scene: by the job's word counts, else by time."""
    if settings.scene_words and sum(settings.scene_words) == len(words):
        grouped, start = [], 0
        for count in settings.scene_words:
            grouped.append(words[start : start + count])
            start += count
        return grouped
    ends = [*cuts[1:], total]
    return [[w for w in words if a <= w.start < b] for a, b in zip(cuts, ends, strict=True)]


def _render(ctx: JobContext, *, episode: bool) -> list[ProducedFile]:
    settings = RenderSettings.from_params(ctx.params)
    tools = ctx.tools
    if not tools.ffmpeg or not tools.ffprobe:
        raise FatalJobError(
            "FFmpeg not found (Windows: winget install Gyan.FFmpeg)", code="tool_missing"
        )
    if tools.caption_font is None or not tools.caption_font.is_file():
        raise FatalJobError("no caption font found; set ACCC_CAPTION_FONT", code="tool_missing")
    info = ffmpeg_info(tools.ffmpeg)
    if info.missing:
        raise FatalJobError(
            f"this FFmpeg build lacks {', '.join(info.missing)}", code="tool_missing"
        )
    images = ctx.inputs.get("backgrounds" if episode else "images", [])
    pictures = ctx.inputs.get("characters", []) if episode else []
    narration = (ctx.inputs.get("narration") or [None])[0]
    captions = (ctx.inputs.get("captions") or [None])[0]
    timings = (ctx.inputs.get("timings") or [None])[0]
    music = (ctx.inputs.get("music") or [None])[0]
    if not images or narration is None:
        raise FatalJobError(
            "a render needs at least one image and the narration", code="missing_inputs"
        )
    uses: list[CastUse] = []
    if episode:
        try:
            uses = parse_cast(ctx.params.get("scene_cast") or [], len(images), len(pictures))
        except (CastError, KeyError, TypeError, ValueError) as error:
            raise FatalJobError(f"scene_cast: {error}", code="invalid_cast") from None

    # 1. How long, and how loud, is the narration?
    ctx.progress(0.02, "measuring the narration")
    facts = probe(ctx, tools.ffprobe, narration, "-show_entries", "format=duration")
    narration_seconds = float(facts.get("format", {}).get("duration") or 0)
    if narration_seconds <= 0:
        raise FatalJobError("the narration has no length", code="invalid_narration")
    total = narration_seconds + settings.end_padding
    if total > settings.max_duration:
        raise FatalJobError(
            f"the narration lasts {narration_seconds:.1f}s; with {settings.end_padding}s of "
            f"padding that exceeds the {settings.max_duration:.0f}s limit",
            code="too_long",
        )
    clips = _scene_clips(
        ctx, tools.ffprobe, settings, len(images), [] if episode else ctx.inputs.get("clips", [])
    )
    frames, cuts = _scene_plan(ctx, settings, images, timings, total)
    font = tools.caption_font.read_bytes()
    style = _style(ctx, settings, info.filters, font_family(font), len(images))

    # 2. The sound: narration, music bed, scene-change effects.
    sound_report: dict[str, object] = {}
    whoosh_at = whoosh_times(cuts) if style["whoosh"] else []
    if music is not None:
        lacking = [f for f in MUSIC_FILTERS if f not in info.filters]
        if lacking:
            raise FatalJobError(
                f"this FFmpeg build lacks {', '.join(lacking)} (needed for music)",
                code="tool_missing",
            )
    if music is not None or whoosh_at:
        ctx.progress(0.03, "mixing the sound")
        mixed, sound_report = _mix_sound(
            ctx, tools.ffmpeg, narration, music, whoosh_at, total, settings
        )
        sound, _ = _level(ctx, tools.ffmpeg, mixed, settings.loudness)
    else:
        sound, _ = _level(ctx, tools.ffmpeg, narration, settings.loudness)

    # 3. Captions, font and the filter graph.
    cues = parse_srt(captions.read_text(encoding="utf-8-sig")) if captions else []
    if settings.caption_style == "none":
        cues = []
    (ctx.workdir / "font.ttf").write_bytes(font)
    ass_file = None
    lines: list = []
    if style["captions"] == "pop" and cues:
        groups = caption_words(cues, _timing_words(timings))
        (ctx.workdir / "captions.ass").write_text(
            ass_captions(groups, settings, str(font_family(font))), encoding="utf-8"
        )
        ass_file = "captions.ass"
    else:
        lines = layout_captions(cues, settings)
        for index, line in enumerate(lines):
            (ctx.workdir / f"cap_{index:03d}.txt").write_text(line.text, encoding="utf-8")
    xfade = style["xfade"] if len(images) > 1 else None
    seconds: list[float] = []
    if episode:
        starts = segment_starts(frames, settings, xfade is not None)
        lengths = segment_lengths(frames, settings, xfade is not None)
        seconds = [n / settings.fps for n in lengths]
        by_scene = _scene_words(settings, _timing_words(timings) or [], cuts, total)
        speech = [
            speech_intervals(by_scene[u.scene], starts[u.scene], starts[u.scene] + seconds[u.scene])
            if u.speaking
            else []
            for u in uses
        ]
        if ass_file:
            caption_filters = [f"ass={ass_file}:fontsdir=."]
        else:
            caption_filters = [
                caption_filter(line, f"cap_{i:03d}.txt", "font.ttf") for i, line in enumerate(lines)
            ]
        graph = episode_filtergraph(
            frames,
            uses,
            speech,
            settings,
            len(images) + len(uses),
            total,
            caption_filters=caption_filters,
            transition=xfade,  # type: ignore[arg-type]
            grade=str(style["grade_filter"]),
        )
    else:
        graph = build_filtergraph(
            frames,
            lines,
            settings,
            len(images),
            total,
            transition=xfade,  # type: ignore[arg-type]
            grade=str(style["grade_filter"]),
            ass_file=ass_file,
            clips={scene: clip for scene, (_, clip) in clips.items()},
        )
    (ctx.workdir / "filter.txt").write_text(graph, encoding="utf-8")
    ctx.log(
        f"render: {len(images)} scene(s), {len(clips)} of them moving clips, "
        f"{len(cues)} caption(s), {total:.1f}s; captions "
        f"{style['captions']}, transition {style['transition']}, grade {style['grade']}"
    )

    # 4. Render.
    preset, crf = QUALITY.get(settings.quality, QUALITY["standard"])
    args = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-y",
    ]
    for index, image in enumerate(images):
        if index in clips:  # takes the place of the picture
            # One decoder thread each: they play one after another, and threads hold frames.
            args += ["-threads", "1", "-i", str(clips[index][0])]
        else:
            args += ["-i", str(image)]
    for use in uses:  # each use is its own input: a shared, split picture would pile up frames
        args += ["-loop", "1", "-framerate", str(settings.fps)]
        args += ["-t", f"{seconds[use.scene] + 1:.3f}", "-i", str(pictures[use.character])]
    args += ["-i", str(sound)]
    args += (
        ["-/filter_complex"] if info.reads_options_from_files else ["-filter_complex_script"]
    ) + ["filter.txt"]
    output = ctx.workdir / "video.mp4"
    args += [
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv",
        "-r", str(settings.fps), "-g", str(settings.fps * 2),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-t", f"{total:.3f}", output.name,
    ]  # fmt: skip

    def on_progress(line: str) -> None:
        key, _, value = line.partition("=")
        if key == "out_time_us" and value.strip().isdigit():
            done = min(1.0, int(value) / 1_000_000 / total)
            ctx.progress(0.05 + 0.85 * done, f"rendering {done:.0%}")

    ctx.progress(0.05, "rendering")
    run_tool(ctx, args, cwd=ctx.workdir, label="render", on_line=on_progress)

    # 5. Check the export.
    ctx.progress(0.92, "checking the video")
    facts = probe(ctx, tools.ffprobe, output, "-show_format", "-show_streams")
    measured = _measure(ctx, tools.ffmpeg, output, settings.loudness, "loudness check")
    report = validate_export(
        facts,
        measured,
        settings=settings,
        expected_seconds=total,
        max_bytes=ctx.manifest.limits.max_output_bytes,
    )
    report["inputs"] = {
        "images": len(images),
        "captions": len(cues),
        "narration_seconds": round(narration_seconds, 3),
    }
    report["inputs"]["clips"] = len(clips)
    report["scenes"] = [
        {
            "image": index + 1,
            "starts_at": round(cut, 3),
            "seconds": round(n / settings.fps, 3),
            "source": "clip" if index in clips else "picture",
        }
        for index, (cut, n) in enumerate(zip(cuts, frames, strict=True))
    ]
    shown = (
        transition_plan(frames, settings.fps, settings.transition_seconds)[0] if xfade else frames
    )
    for index, (_, clip) in clips.items():
        slower, hold = clip_timing(shown[index], clip.seconds, settings.fps)
        report["scenes"][index]["clip"] = {
            "seconds": round(clip.seconds, 3),
            "slowed_by": round(slower, 3),
            "last_frame_held_seconds": round(hold, 3),
        }
    report["scene_timing"] = "narration" if settings.scene_words else "equal"
    report.update(sound_report)
    if episode:
        report["inputs"]["characters"] = len(pictures)
        report["cast"] = [
            {
                "scene": u.scene + 1,
                "character": u.character,
                "position": u.position,
                "enter": u.enter,
                "speaking": u.speaking,
            }
            for u in uses
        ]
        report["aspect"] = "landscape" if settings.width > settings.height else "vertical"
    report["style"] = {
        "captions": "none" if settings.caption_style == "none" else style["captions"],
        "transition": style["transition"],
        "grade": style["grade"],
        "whoosh": style["whoosh"],
        "motions": [
            "clip" if i in clips else scene_motion(i, settings) for i in range(len(images))
        ],
    }
    report_path = ctx.workdir / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    failed = [c for c in report["checks"] if not c["passed"]]
    for item in failed:
        ctx.log(f"check failed: {item['name']}: expected {item['expected']}, got {item['actual']}")
    if failed:
        names = ", ".join(c["name"] for c in failed)
        raise FatalJobError(f"the video failed its checks: {names}", code="validation_failed")
    ctx.progress(1.0, "video ready")
    return [
        ProducedFile(
            path=output,
            role="video",
            media_type="video/mp4",
            metadata={
                "duration_seconds": report["video"]["duration_seconds"],
                "width": settings.width,
                "height": settings.height,
                "fps": settings.fps,
                "validation": "passed",
            },
        ),
        ProducedFile(
            path=report_path,
            role="report",
            media_type="application/json",
            metadata={"passed": True, "checks": len(report["checks"])},
        ),
    ]
