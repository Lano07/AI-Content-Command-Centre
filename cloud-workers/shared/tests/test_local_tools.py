"""Milestone 2 on the worker: input downloads, external programs, and real renders.

The FFmpeg tests run when FFmpeg is installed (they render a few seconds of video).
The Kokoro test runs only when ACCC_TEST_KOKORO_MODELS points at a folder holding the
model files and tools/kokoro/.venv exists (`uv run accc tools install` creates both).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from accc_worker.context import JobContext
from accc_worker.errors import JobCancelled, LeaseLostError, RequestRejected
from accc_worker.handlers.ffmpeg import vertical_short
from accc_worker.handlers.kokoro import language_of, narration
from accc_worker.handlers.mock import narration as mock_narration
from accc_worker.handlers.mock import placeholder_image
from accc_worker.media import encode_png_rgb
from accc_worker.narration import parse_srt
from accc_worker.process import ToolFailed, run_tool
from accc_worker.protocol import JobManifest, ProducedFile
from accc_worker.runner import Worker
from accc_worker.tools import ToolConfig, engine_problems
from accc_worker.transport import HeartbeatResult

REPO = Path(__file__).resolve().parents[3]
HAS_FFMPEG = engine_problems(ToolConfig.from_environment())["ffmpeg"] is None


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- input downloads in the runner ----------------------------------------------------------


class InputTransport:
    """An in-memory job source that serves input files."""

    def __init__(
        self, manifest: JobManifest, files: dict[str, bytes], error: Exception | None = None
    ):
        self.queue = [manifest]
        self.files = files
        self.error = error
        self.failed: list[dict[str, Any]] = []
        self.completed: list[Any] = []

    def claim(self, worker_id, providers, engines):  # type: ignore[no-untyped-def]
        return self.queue.pop(0) if self.queue else None

    def heartbeat(self, job, phase, progress, message):  # type: ignore[no-untyped-def]
        return HeartbeatResult("2099-01-01T00:00:00Z", False)

    def download_input(self, job, item, destination: Path) -> None:  # type: ignore[no-untyped-def]
        if self.error:
            raise self.error
        destination.write_bytes(self.files[item.asset_id])

    def upload_output(self, job, output, path) -> None:  # type: ignore[no-untyped-def]
        pass

    def complete(self, job, outputs, metrics, log_tail):  # type: ignore[no-untyped-def]
        self.completed.append(outputs)
        return {}

    def fail(self, job, code, message, retryable, log_tail):  # type: ignore[no-untyped-def]
        self.failed.append({"code": code, "message": message, "retryable": retryable})
        return {}


FILES = {"ast_a": b"first image", "ast_b": b"second image", "ast_c": b"narration"}


def input_manifest(manifest_data, corrupt: bool = False) -> JobManifest:  # type: ignore[no-untyped-def]
    data = manifest_data()
    data["inputs"] = [
        {
            "role": role,
            "asset_id": asset,
            "filename": name,
            "media_type": kind,
            "size": len(FILES[asset]),
            "sha256": "0" * 64 if corrupt else sha(FILES[asset]),
        }
        for role, asset, name, kind in (
            ("images", "ast_a", "scene.png", "image/png"),
            ("images", "ast_b", "scene.png", "image/png"),
            ("narration", "ast_c", "narration.wav", "audio/wav"),
        )
    ]
    return JobManifest.from_dict(data)


def test_inputs_are_downloaded_in_order_before_the_handler_runs(manifest_data, tmp_path) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, list[bytes]] = {}

    def handler(ctx: JobContext) -> list[ProducedFile]:
        for role, paths in ctx.inputs.items():
            seen[role] = [p.read_bytes() for p in paths]
            assert all(p.parent == ctx.workdir / "inputs" for p in paths)
        return placeholder_image(ctx)

    transport = InputTransport(input_manifest(manifest_data), FILES)
    worker = Worker(
        transport,
        worker_id="w",
        providers=["mock"],
        engines=["mock"],
        workdir_root=tmp_path,
        handler_lookup=lambda e, k: handler,
        tools=ToolConfig(),
    )
    outcome = worker.run_once()
    assert outcome is not None and outcome.status == "completed", transport.failed
    assert seen == {"images": [b"first image", b"second image"], "narration": [b"narration"]}


@pytest.mark.parametrize(
    ("error", "corrupt", "code", "retryable"),
    [
        (None, True, "input_corrupted", True),
        (RequestRejected("GET input: HTTP 404", 404), False, "input_unavailable", False),
    ],
)
def test_bad_inputs_fail_the_job(manifest_data, tmp_path, error, corrupt, code, retryable) -> None:  # type: ignore[no-untyped-def]
    transport = InputTransport(input_manifest(manifest_data, corrupt), FILES, error)
    worker = Worker(
        transport,
        worker_id="w",
        providers=["mock"],
        engines=["mock"],
        workdir_root=tmp_path,
        tools=ToolConfig(),
    )
    outcome = worker.run_once()
    assert outcome is not None and outcome.status == "failed"
    assert transport.failed == [
        {"code": code, "message": transport.failed[0]["message"], "retryable": retryable}
    ]


def test_a_lost_lease_while_downloading_reports_nothing(manifest_data, tmp_path) -> None:  # type: ignore[no-untyped-def]
    transport = InputTransport(input_manifest(manifest_data), FILES, LeaseLostError("gone"))
    worker = Worker(
        transport,
        worker_id="w",
        providers=["mock"],
        engines=["mock"],
        workdir_root=tmp_path,
        tools=ToolConfig(),
    )
    outcome = worker.run_once()
    assert outcome is not None and outcome.status == "lease_lost"
    assert transport.failed == [] and transport.completed == []


# -- running external programs -------------------------------------------------------------


def context(
    make_manifest, workdir: Path, tools: ToolConfig | None = None, **kwargs: Any
) -> JobContext:  # type: ignore[no-untyped-def]
    workdir.mkdir(parents=True, exist_ok=True)
    return JobContext(
        manifest=make_manifest(**kwargs), workdir=workdir, tools=tools or ToolConfig()
    )


def test_run_tool_streams_lines_and_reports_failures(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = context(make_manifest, tmp_path)
    lines: list[str] = []
    script = "import sys; print('one'); print('two'); print('oops', file=sys.stderr)"
    result = run_tool(
        ctx, [sys.executable, "-c", script], cwd=tmp_path, label="demo", on_line=lines.append
    )
    assert lines == ["one", "two"]
    assert result.returncode == 0 and "oops" in result.stderr_tail
    with pytest.raises(ToolFailed, match=r"demo failed \(exit code 3\): bad input"):
        failing = "import sys; print('bad input', file=sys.stderr); sys.exit(3)"
        run_tool(ctx, [sys.executable, "-c", failing], cwd=tmp_path, label="demo")


def test_cancelling_stops_a_running_program(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = context(make_manifest, tmp_path)
    threading.Timer(0.5, lambda: ctx.cancel("cancelled by the command centre")).start()
    started = time.monotonic()
    with pytest.raises(JobCancelled, match="cancelled by the command centre"):
        run_tool(
            ctx, [sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path, label="sleep"
        )
    assert time.monotonic() - started < 10


# -- real renders with FFmpeg ----------------------------------------------------------------


def mock_scene(make_manifest, tmp_path: Path, images: int = 2) -> dict[str, list[Path]]:  # type: ignore[no-untyped-def]
    """Make placeholder images and mock narration with the real mock handlers."""
    found: dict[str, list[Path]] = {"images": [], "narration": [], "captions": []}
    for i in range(images):
        ctx = context(
            make_manifest,
            tmp_path / f"img{i}",
            parameters={"prompt": f"scene {i}", "width": 360, "height": 640, "simulate_seconds": 0},
        )
        found["images"].append(placeholder_image(ctx)[0].path)
    ctx = context(
        make_manifest,
        tmp_path / "voice",
        key="mock.narration",
        parameters={"text": "A fox runs. The snow is deep.", "simulate_seconds": 0},
    )
    for produced in mock_narration(ctx):
        found[produced.role].append(produced.path)
    return found


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with drawtext, zoompan, loudnorm and libx264 is not installed"
)
def test_a_real_render_passes_its_checks(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = ToolConfig.from_environment()
    ctx = context(
        make_manifest,
        tmp_path / "render",
        tools,
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={"quality": "draft"},
        max_output_bytes=100 * 1024 * 1024,
    )
    ctx.inputs = mock_scene(make_manifest, tmp_path)
    files = vertical_short(ctx)
    assert [(f.role, f.media_type) for f in files] == [
        ("video", "video/mp4"),
        ("report", "application/json"),
    ]
    report = json.loads(files[1].path.read_text(encoding="utf-8"))
    assert report["passed"], report
    assert {c["name"] for c in report["checks"]} >= {"resolution", "loudness", "frame rate"}
    assert files[0].path.read_bytes()[4:8] == b"ftyp"


@pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
def test_a_render_longer_than_the_limit_is_refused(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = context(
        make_manifest,
        tmp_path / "render",
        ToolConfig.from_environment(),
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={"max_duration_seconds": 1},
    )
    ctx.inputs = mock_scene(make_manifest, tmp_path, images=1)
    with pytest.raises(Exception, match="exceeds the 1s limit") as info:
        vertical_short(ctx)
    assert getattr(info.value, "code", "") == "too_long"


def test_missing_tools_fail_clearly(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    render = context(
        make_manifest, tmp_path / "r", ToolConfig(), key="editing.vertical-short", engine="ffmpeg"
    )
    with pytest.raises(Exception, match="FFmpeg not found") as info:
        vertical_short(render)
    assert getattr(info.value, "code", "") == "tool_missing"
    voice = context(
        make_manifest,
        tmp_path / "v",
        ToolConfig(tools_dir=tmp_path, models_dir=tmp_path),
        key="voice.kokoro-narration",
        engine="kokoro",
        parameters={"text": "Hello."},
    )
    with pytest.raises(Exception, match="Kokoro environment not found") as info:
        narration(voice)
    assert getattr(info.value, "code", "") == "tool_missing"


def test_voices_choose_their_accent() -> None:
    assert language_of("af_heart") == "en-us"
    assert language_of("bm_george") == "en-gb"


# -- a real narration with Kokoro (optional) -----------------------------------------------

KOKORO_MODELS = os.environ.get("ACCC_TEST_KOKORO_MODELS")


@pytest.mark.skipif(
    not KOKORO_MODELS or not (REPO / "tools" / "kokoro" / ".venv").is_dir(),
    reason="set ACCC_TEST_KOKORO_MODELS and run `uv run accc tools install` to test Kokoro",
)
def test_a_real_kokoro_narration(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = ToolConfig(tools_dir=REPO / "tools", models_dir=Path(str(KOKORO_MODELS)))
    text = "A red fox steps out of the forest. The snow is fresh, and the world is quiet."
    ctx = context(
        make_manifest,
        tmp_path / "voice",
        tools,
        key="voice.kokoro-narration",
        engine="kokoro",
        parameters={"text": text, "voice": "af_heart"},
    )
    files = {f.role: f for f in narration(ctx)}
    assert set(files) == {"narration", "captions", "timings"}
    cues = parse_srt(files["captions"].path.read_text(encoding="utf-8"))
    assert cues[0].text == "A red fox steps" and len(cues) >= 4
    assert files["narration"].metadata["duration_seconds"] > 3
    timings = json.loads(files["timings"].path.read_text(encoding="utf-8"))
    assert [s["text"] for s in timings["sentences"]] == [
        "A red fox steps out of the forest.",
        "The snow is fresh, and the world is quiet.",
    ]
    shutil.rmtree(tmp_path / "voice" / "speech")


def tone_wav(path: Path, seconds: float = 2.0, rate: int = 44100) -> Path:
    """A quiet stereo test tone, standing in for a music track."""
    import math
    import struct
    import wave

    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        frames = bytearray()
        for n in range(int(seconds * rate)):
            value = int(6000 * math.sin(2 * math.pi * 220 * n / rate))
            frames += struct.pack("<hh", value, value)
        out.writeframes(bytes(frames))
    return path


def timings_from_captions(captions: Path, out: Path) -> Path:
    """Word timings like the Kokoro handler writes, spread evenly over each caption."""
    words = []
    for cue in parse_srt(captions.read_text(encoding="utf-8")):
        parts = cue.text.split()
        step = (cue.end - cue.start) / len(parts)
        for i, word in enumerate(parts):
            words.append(
                {"text": word, "start": cue.start + i * step, "end": cue.start + (i + 1) * step}
            )
    out.write_text(json.dumps({"words": words}), encoding="utf-8")
    return out


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with drawtext, zoompan, loudnorm and libx264 is not installed"
)
def test_a_version_2_render_times_scenes_and_mixes_music(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    media = mock_scene(make_manifest, tmp_path)
    timings = timings_from_captions(media["captions"][0], tmp_path / "timings.json")
    words = json.loads(timings.read_text(encoding="utf-8"))["words"]
    ctx = context(
        make_manifest,
        tmp_path / "render",
        ToolConfig.from_environment(),
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={"quality": "draft", "scene_words": [3, len(words) - 3]},
        max_output_bytes=100 * 1024 * 1024,
    )
    ctx.inputs = {**media, "timings": [timings], "music": [tone_wav(tmp_path / "music.wav")]}
    files = vertical_short(ctx)
    report = json.loads(files[1].path.read_text(encoding="utf-8"))
    assert report["passed"], report
    assert report["scene_timing"] == "narration"
    second = report["scenes"][1]["starts_at"]
    assert words[2]["end"] <= second <= words[3]["start"]
    assert report["music"]["relative_db"] == -18 and report["music"]["ducking"] is True
    assert {c["name"] for c in report["checks"]} >= {"loudness", "duration"}

    # A mismatch between the scenes and the narration fails clearly.
    bad = context(
        make_manifest,
        tmp_path / "bad",
        ToolConfig.from_environment(),
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={"scene_words": [1, 1]},
    )
    bad.inputs = {**media, "timings": [timings]}
    with pytest.raises(Exception, match="scene timing") as info:
        vertical_short(bad)
    assert getattr(info.value, "code", "") == "scene_timing_mismatch"


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with drawtext, zoompan, loudnorm and libx264 is not installed"
)
def test_a_version_3_render_has_style(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    media = mock_scene(make_manifest, tmp_path, images=3)
    timings = timings_from_captions(media["captions"][0], tmp_path / "timings.json")
    words = json.loads(timings.read_text(encoding="utf-8"))["words"]
    third = len(words) // 3
    ctx = context(
        make_manifest,
        tmp_path / "render",
        ToolConfig.from_environment(),
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={
            "quality": "draft",
            "scene_words": [third, third, len(words) - 2 * third],
            "scene_motions": ["push_in", "pan_up", "auto"],
            "caption_style": "pop",
            "transition": "fade",
            "grade": "cinematic",
            "whoosh": True,
        },
        max_output_bytes=100 * 1024 * 1024,
    )
    ctx.inputs = {**media, "timings": [timings], "music": [tone_wav(tmp_path / "music.wav")]}
    files = vertical_short(ctx)
    report = json.loads(files[1].path.read_text(encoding="utf-8"))
    assert report["passed"], report
    assert report["style"] == {
        "captions": "pop",
        "transition": "fade",
        "grade": "cinematic",
        "whoosh": True,
        "motions": ["push_in", "pan_up", "pan_right"],
    }
    assert report["whoosh"]["count"] == 2 and report["music"]["relative_db"] == -18
    assert (ctx.workdir / "captions.ass").read_text(encoding="utf-8").count("Dialogue:") == len(
        words
    )
    # The blends do not move the cuts: the second scene still starts on its first word.
    assert words[third - 1]["end"] <= report["scenes"][1]["starts_at"] <= words[third]["start"]


def flat_clip(tools: ToolConfig, path: Path, colour: tuple[int, int, int], seconds: float) -> Path:
    """A small H.264 clip of one colour, stored in the HD colour formula like Kaggle's clips."""
    red, green, blue = colour
    source = f"color=c=0x{red:02x}{green:02x}{blue:02x}:s=270x480:r=24:d={seconds},format=gbrp"
    args = [str(tools.ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", source]
    args += ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"]
    args += ["-c:v", "libx264", "-crf", "10", "-colorspace", "bt709", str(path)]
    subprocess.run(args, check=True)
    return path


def colour_at(tools: ToolConfig, video: Path, seconds: float) -> tuple[int, ...]:
    """The colour a player shows in the middle of the frame (HD formula), near the top."""
    args = [str(tools.ffmpeg), "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(video)]
    args += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
    raw = subprocess.run(args, check=True, capture_output=True).stdout
    size, row = 1080 * 1920, 480
    y = (raw[row * 1080 + 540] - 16) * 255 / 219
    u = (raw[size + row // 2 * 540 + 270] - 128) * 255 / 224
    v = (raw[size + size // 4 + row // 2 * 540 + 270] - 128) * 255 / 224
    rgb = (y + 1.5748 * v, y - 0.1873 * u - 0.4681 * v, y + 1.8556 * u)
    return tuple(round(min(255, max(0, c))) for c in rgb)


@pytest.mark.skipif(
    not HAS_FFMPEG, reason="FFmpeg with drawtext, zoompan, loudnorm and libx264 is not installed"
)
def test_a_version_4_render_plays_clips_in_true_colours(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = ToolConfig.from_environment()
    media = mock_scene(make_manifest, tmp_path, images=1)
    red, wheat, green, blue = (200, 40, 30), (214, 170, 80), (60, 150, 60), (40, 70, 180)
    pictures = []
    for index, colour in enumerate((red, green, red)):
        path = tmp_path / f"picture{index}.png"
        path.write_bytes(encode_png_rgb(90, 160, [bytes(colour) * 90] * 160))
        pictures.append(path)
    clips = [
        flat_clip(tools, tmp_path / "wheat.mp4", wheat, 6.0),
        flat_clip(tools, tmp_path / "blue.mp4", blue, 0.5),
    ]
    ctx = context(
        make_manifest,
        tmp_path / "render",
        tools,
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={
            "quality": "draft",
            "scene_clips": [1, 0, 2],
            "transition": "fade",
            "grade": "none",
            "caption_style": "none",
        },
        max_output_bytes=100 * 1024 * 1024,
    )
    ctx.inputs = {**media, "images": pictures, "clips": clips}
    video, report_file = vertical_short(ctx)
    report = json.loads(report_file.path.read_text(encoding="utf-8"))
    assert report["passed"], report
    scenes = report["scenes"]
    assert [s["source"] for s in scenes] == ["clip", "picture", "clip"]
    assert report["style"]["motions"] == ["clip", "pull_out", "clip"]
    assert report["inputs"]["clips"] == 2
    assert scenes[0]["clip"]["slowed_by"] == 1  # longer than its scene: it just stops
    assert scenes[2]["clip"]["slowed_by"] == 1.5  # far too short: slowed, then held
    assert scenes[2]["clip"]["last_frame_held_seconds"] > 0
    for scene, colour in zip(scenes, (wheat, green, blue), strict=True):
        shown = colour_at(tools, video.path, scene["starts_at"] + scene["seconds"] / 2)
        assert all(abs(a - b) <= 4 for a, b in zip(shown, colour, strict=True)), (shown, colour)

    bad = context(
        make_manifest,
        tmp_path / "bad",
        tools,
        key="editing.vertical-short",
        engine="ffmpeg",
        parameters={"scene_clips": [3]},
    )
    bad.inputs = {**media, "clips": clips}
    with pytest.raises(Exception, match="scene 1 asks for clip 3, but 2 were given") as info:
        vertical_short(bad)
    assert getattr(info.value, "code", "") == "invalid_clips"
