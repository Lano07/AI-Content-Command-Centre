"""Vertical Short renderer (engine ``ffmpeg``): images + narration + captions -> MP4.

Steps: measure the narration's length and loudness, render with FFmpeg (motion,
burned-in captions, normalised sound), then check the result with ffprobe and a
second loudness measurement. A video that fails a check is not returned: the job
fails with the list of failed checks, so a broken export never reaches review.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError
from accc_worker.narration import parse_srt
from accc_worker.process import run_tool
from accc_worker.protocol import ProducedFile
from accc_worker.render import (
    QUALITY,
    Loudness,
    RenderSettings,
    build_filtergraph,
    layout_captions,
    level_filter,
    measure_filter,
    parse_loudnorm,
    scene_frames,
    validate_export,
)
from accc_worker.tools import ffmpeg_info


def _probe(ctx: JobContext, ffprobe: str, path: Path, *entries: str) -> dict:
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


def vertical_short(ctx: JobContext) -> list[ProducedFile]:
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
    images = ctx.inputs.get("images", [])
    narration = (ctx.inputs.get("narration") or [None])[0]
    captions = (ctx.inputs.get("captions") or [None])[0]
    if not images or narration is None:
        raise FatalJobError(
            "a render needs at least one image and the narration", code="missing_inputs"
        )

    # 1. How long, and how loud, is the narration?
    ctx.progress(0.02, "measuring the narration")
    probe = _probe(ctx, tools.ffprobe, narration, "-show_entries", "format=duration")
    narration_seconds = float(probe.get("format", {}).get("duration") or 0)
    if narration_seconds <= 0:
        raise FatalJobError("the narration has no length", code="invalid_narration")
    total = narration_seconds + settings.end_padding
    if total > settings.max_duration:
        raise FatalJobError(
            f"the narration lasts {narration_seconds:.1f}s; with {settings.end_padding}s of "
            f"padding that exceeds the {settings.max_duration:.0f}s limit",
            code="too_long",
        )
    sound, _ = _level(ctx, tools.ffmpeg, narration, settings.loudness)

    # 2. Captions, font and the filter graph.
    cues = parse_srt(captions.read_text(encoding="utf-8-sig")) if captions else []
    lines = layout_captions(cues, settings)
    for index, line in enumerate(lines):
        (ctx.workdir / f"cap_{index:03d}.txt").write_text(line.text, encoding="utf-8")
    shutil.copyfile(tools.caption_font, ctx.workdir / "font.ttf")
    frames = scene_frames(total, settings.fps, len(images))
    graph = build_filtergraph(frames, lines, settings, len(images), total)
    (ctx.workdir / "filter.txt").write_text(graph, encoding="utf-8")
    ctx.log(f"render: {len(images)} image(s), {len(cues)} caption(s), {total:.1f}s")

    # 3. Render.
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
    for image in images:
        args += ["-i", str(image)]
    args += ["-i", str(sound)]
    args += (
        ["-/filter_complex"] if info.reads_options_from_files else ["-filter_complex_script"]
    ) + ["filter.txt"]
    output = ctx.workdir / "video.mp4"
    args += [
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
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

    # 4. Check the export.
    ctx.progress(0.92, "checking the video")
    probe = _probe(ctx, tools.ffprobe, output, "-show_format", "-show_streams")
    measured = _measure(ctx, tools.ffmpeg, output, settings.loudness, "loudness check")
    report = validate_export(
        probe,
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
                "width": 1080,
                "height": 1920,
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
