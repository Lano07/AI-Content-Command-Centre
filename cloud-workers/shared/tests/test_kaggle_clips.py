"""Milestone 8: scene pictures become video clips on Kaggle's free GPUs (ADR-037).

The handler is tested against the stand-in Kaggle CLI (``fixtures/fake_kaggle.py``), and the
planning parts of the remote script (which need no GPU) directly. The whole remote script runs
for real, with tiny models, in ``test_the_remote_script_makes_clips`` when
ACCC_TEST_DIFFUSERS_PYTHON points at a Python with torch, diffusers, transformers, tokenizers
and imageio-ffmpeg.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import types
from pathlib import Path
from typing import Any

import pytest

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobCancelled
from accc_worker.handlers import get_handler
from accc_worker.handlers.kaggle_clips import TEMPLATE, build_job, pack_pictures, scene_clips
from accc_worker.kaggle import MAX_SCRIPT_BYTES, render_script, room_for_files
from accc_worker.protocol import JobManifest
from accc_worker.tools import ToolConfig

REPO = Path(__file__).resolve().parents[3]
FAKE = Path(__file__).parent / "fixtures" / "fake_kaggle.py"
WORKFLOW = json.loads((REPO / "workflows" / "video" / "wan-scenes.v1.json").read_text("utf-8"))
FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="FFmpeg is not installed")
MOTIONS = ["The fox trots towards us. The camera stays still.", "Snow drifts down."]


def script_module(**job: Any) -> types.ModuleType:
    """The remote script as a module, with a job filled in (importing it runs nothing)."""
    source = render_script(
        TEMPLATE.read_text(encoding="utf-8"), {"job_id": "job_1", "attempt": 1, **job}
    )
    module = types.ModuleType("wan_scenes")
    exec(compile(source, "wan_scenes.py", "exec"), module.__dict__)  # noqa: S102 - our own file
    return module


# -- the plan, worked out before any GPU is used -----------------------------------------------


@pytest.mark.parametrize("seconds", [1.0, 2.1, 2.9, 3.4, 4.2, 5.0, 5.1])
def test_a_clip_has_enough_frames_for_its_scene(seconds: float) -> None:
    script = script_module()
    made = script.frames_made(seconds, 30)
    assert made % 4 == 1 and 33 <= made <= 81  # what the model can make
    assert (made - 1) / 16 >= min(5.0, (round(seconds * 30) - 1) / 30) - 1e-9
    wanted = script.frames_out(seconds, 30)
    places = script.positions(made, wanted, 30)
    assert len(places) == wanted and places[0] == 0 and max(places) <= made - 1
    if seconds <= 5.0:  # normal speed: 16 of the model's frames per second
        assert places[1] == pytest.approx(16 / 30)


def test_a_long_scene_plays_its_clip_slower() -> None:
    script = script_module()
    assert script.frames_made(7.5, 30) == 81
    places = script.positions(81, 225, 30)
    assert places[-1] == 80  # the whole movement is used
    assert places[1] == pytest.approx(80 / 224)


def test_frames_are_enlarged_to_fill_the_video() -> None:
    script = script_module()
    assert script.cover(1920, 3328, 1080, 1920) == (1108, 1920, 14, 0)
    assert script.cover(2176, 3840, 1080, 1920) == (1088, 1920, 4, 0)
    assert script.cover(1080, 1920, 1080, 1920) == (1080, 1920, 0, 0)


def test_the_four_steps_follow_the_models_schedule() -> None:
    script = script_module()
    assert [round(s, 4) for s in script.SIGMAS] == [1.0, 0.9375, 0.8333, 0.625, 0.0]
    # The high-noise half works above the model's boundary (0.9), the low-noise half below it.
    assert all(script.SIGMAS[i] >= 0.9 for i in script.STEPS["high"])
    assert all(script.SIGMAS[i] < 0.9 for i in script.STEPS["low"])


def test_the_pictures_travel_inside_the_script() -> None:
    files = [bytes(range(256)) * 9, b"\xff\xd8 second picture"]
    job = {"job_id": "job_1", "attempt": 1, "picture_bytes": [len(f) for f in files]}
    source = render_script(TEMPLATE.read_text(encoding="utf-8"), job, files)
    module = types.ModuleType("wan_scenes")
    exec(compile(source, "wan_scenes.py", "exec"), module.__dict__)  # noqa: S102 - our own file
    assert module.pictures() == files
    assert max(len(line) for line in source.splitlines()) < 400
    module.JOB["picture_bytes"][1] -= 1
    with pytest.raises(ValueError, match="damaged"):
        module.pictures()


def test_the_script_stays_under_kaggles_size_limit() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    job = {"job_id": "job_1", "attempt": 1}
    room = room_for_files(template, job)
    assert room > 600_000
    full = render_script(template, job, [os.urandom(room)])
    assert MAX_SCRIPT_BYTES - 500 < len(full.encode()) <= MAX_SCRIPT_BYTES < 1_000_000
    with pytest.raises(ValueError, match="too large"):
        render_script(template, job, [os.urandom(room + 1000)])


def test_problems_on_kaggle_are_named() -> None:
    script = script_module()
    assert script.classify(script.NoSpace("high needs 11 GB")) == "no_space"
    assert script.classify(RuntimeError("CUDA out of memory. Tried to allocate")) == "out_of_memory"
    assert script.classify(OSError("Failed to resolve 'huggingface.co'")) == "no_internet"
    assert script.classify(subprocess.CalledProcessError(1, "pip")) == "install_failed"
    assert script.classify(ValueError("boom")) == "failed"


def test_a_download_that_breaks_off_goes_on(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    script = script_module()
    waits: list[float] = []
    monkeypatch.setattr(script.time, "sleep", waits.append)
    answers: list[Any] = [ConnectionError("reset"), TimeoutError("slow"), "/models/high.gguf"]

    def download() -> str:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert script.persistently(download) == Path("/models/high.gguf")
    assert waits == [20, 60]
    answers[:] = [ConnectionError(str(n)) for n in range(9)]
    with pytest.raises(ConnectionError, match="3"):  # the fourth try is the last
        script.persistently(download)
    missing = OSError("404 not found")
    missing.response = types.SimpleNamespace(status_code=404)  # type: ignore[attr-defined]
    answers[:], waits[:] = [missing], []
    with pytest.raises(OSError, match="404"):
        script.persistently(download)
    assert waits == []


def test_a_full_disk_is_reported_at_once(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    script = script_module()
    waits: list[float] = []
    monkeypatch.setattr(script.time, "sleep", waits.append)

    def download() -> str:
        raise RuntimeError("Data processing error: IO Error: No space left on device (os error 28)")

    with pytest.raises(RuntimeError, match="No space left") as caught:
        script.persistently(download)
    assert waits == []  # trying again would not make room
    assert script.classify(caught.value) == "no_space"


def test_a_model_is_deleted_from_where_it_was_put(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    script = script_module(models={"high": {"repo": "a/b", "revision": "c", "file": "half.gguf"}})
    # The roomiest disk is another one after a large download.
    places = iter([tmp_path / "first", tmp_path / "second"])
    monkeypatch.setattr(script, "scratch", lambda: next(places))

    def download(*, filename: str, local_dir: Path, **_: Any) -> str:
        (local_dir / filename).write_bytes(b"a large model")
        return str(local_dir / filename)

    hub = types.SimpleNamespace(hf_hub_download=download, snapshot_download=None)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    path = script.fetch("high")
    assert path == tmp_path / "first" / "high" / "half.gguf"
    assert script.fetch("high") == path  # not downloaded twice
    script.discard("high")
    assert not path.exists()


class FakeNumbers:
    """Just enough of a torch tensor for ``through_vae``."""

    def __init__(self, finite: bool = True) -> None:
        self.finite = finite

    def to(self, _kind: str) -> FakeNumbers:
        return self

    def float(self) -> FakeNumbers:
        return self

    def all(self) -> bool:
        return self.finite


class FakeVae:
    """A VAE that only manages in full precision, tile by tile, if ``trouble`` says so."""

    def __init__(self, trouble: str) -> None:
        self.trouble, self.dtype, self.tiled, self.calls = trouble, "float16", False, 0

    def to(self, kind: str) -> None:
        self.dtype = kind

    def enable_tiling(self) -> None:
        self.tiled = True

    def clear_cache(self) -> None:
        pass

    def decode(self, _value: FakeNumbers) -> types.SimpleNamespace:
        self.calls += 1
        careful = self.tiled and self.dtype == "float32"
        if self.trouble == "always" or (self.trouble == "memory" and not careful):
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        return types.SimpleNamespace(sample=FakeNumbers(self.trouble != "overflow" or careful))


@pytest.mark.parametrize(
    ("trouble", "calls", "tiled"), [("none", 1, False), ("memory", 2, True), ("overflow", 2, True)]
)
def test_the_frames_are_decoded_even_when_memory_is_short(
    monkeypatch, trouble: str, calls: int, tiled: bool
) -> None:  # type: ignore[no-untyped-def]
    """Losing the clips at the very last step would waste the whole run."""
    torch = types.SimpleNamespace(
        float32="float32",
        isfinite=lambda numbers: numbers,
        cuda=types.SimpleNamespace(is_available=lambda: False),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    script, vae = script_module(), FakeVae(trouble)
    assert script.through_vae(vae, "decode", FakeNumbers()).finite
    assert (vae.calls, vae.tiled) == (calls, tiled)
    # Later clips start with what worked.
    script.through_vae(vae, "decode", FakeNumbers())
    assert vae.calls == calls + 1
    with pytest.raises(RuntimeError, match="out of memory"):  # one clip lost, and it says why
        script.through_vae(FakeVae("always"), "decode", FakeNumbers())


# -- the handler on your computer --------------------------------------------------------------


@pytest.fixture
def clip_ctx(manifest_data, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    state = tmp_path / "kaggle-state"
    state.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_STATE", str(state))
    monkeypatch.setenv("ACCC_KAGGLE_POLL_SECONDS", "0.01")
    tools = ToolConfig(
        ffmpeg=FFMPEG,
        ffprobe=FFPROBE,
        kaggle_command=(sys.executable, str(FAKE)),
        kaggle_username="tester",
        state_dir=tmp_path / "notes",
    )
    pictures = [tmp_path / f"picture-{n}.png" for n in (1, 2)]
    for number, picture in enumerate(pictures):
        subprocess.run(
            [str(FFMPEG), "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", f"testsrc2=s=1080x1920:d=1,hue=h={90 * number}", "-frames:v", "1", str(picture)],
            check=True,
        )  # fmt: skip

    def make(mode: str = "ok", attempt: int = 1, **params: Any) -> JobContext:
        monkeypatch.setenv("FAKE_KAGGLE_MODE", mode)
        data = manifest_data(
            "video.wan-scenes", engine="diffusers", attempt=attempt, max_runtime_seconds=12600
        )
        data["provider_id"] = "kaggle-free"
        data["workflow"]["engine_config"] = WORKFLOW["engine_config"]
        data["parameters"] = {"motions": MOTIONS, "seconds": [2.5, 3.2], "seed": 7, **params}
        data["outputs"] = WORKFLOW["outputs"]
        workdir = tmp_path / f"work-{mode}-{attempt}"
        workdir.mkdir()
        return JobContext(
            manifest=JobManifest.from_dict(data),
            workdir=workdir,
            tools=tools,
            inputs={"pictures": pictures},
        )

    make.state = state  # type: ignore[attr-defined]
    return make


@needs_ffmpeg
def test_pictures_come_back_as_clips(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("ok")
    handler = get_handler("diffusers", "video.wan-scenes")
    assert handler is scene_clips
    files = handler(ctx)
    assert [(f.path.name, f.role, f.media_type) for f in files] == [
        ("scene_01.mp4", "clips", "video/mp4"),
        ("scene_02.mp4", "clips", "video/mp4"),
    ]
    first, second = (f.metadata for f in files)
    assert (first["scene"], first["action"], first["seed"]) == (1, MOTIONS[0], 7)
    assert (second["scene"], second["action"], second["seed"]) == (2, MOTIONS[1], 8)
    assert first["duration_seconds"] == pytest.approx(2.5, abs=0.05)  # measured, not believed
    assert second["duration_seconds"] == pytest.approx(3.2, abs=0.05)
    assert first["kaggle_version"] == 7

    state = json.loads((clip_ctx.state / "state.json").read_text())
    assert state["metadata"]["id"] == "tester/accc-scene-clips"
    assert state["metadata"]["is_private"] == "true" and state["accelerator"] == "NvidiaTeslaT4"
    job = state["job"]
    assert [clip["seconds"] for clip in job["clips"]] == [2.5, 3.2]
    assert (job["width"], job["height"], job["out_width"], job["fps"]) == (480, 832, 1080, 30)
    assert job["models"]["high"]["repo"].startswith("Abiray/") and len(job["picture_bytes"]) == 2
    assert job["time_budget_seconds"] == 3 * 3600 - 900  # Kaggle's own limit is three hours

    script = (ctx.workdir / "kernel" / "run.py").read_text(encoding="utf-8")
    packed = base64.b85decode("".join(script.split('FILES = """')[1].split('"""')[0].split()))
    assert packed[:3] == packed[job["picture_bytes"][0] :][:3] == b"\xff\xd8\xff"  # JPEGs
    assert ctx.metrics["clips"] == 2 and ctx.metrics["without_clip"] == []
    assert ctx.metrics["minutes_on_kaggle"] == 25.0 and ctx.metrics["gpu"] == "2x Tesla T4"


@needs_ffmpeg
def test_an_interrupted_clip_job_costs_no_second_run(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("still_running")
    threading.Timer(1.0, lambda: ctx.cancel("lease lost")).start()  # the laptop fell asleep
    with pytest.raises(JobCancelled):
        scene_clips(ctx)
    files = scene_clips(clip_ctx("ok", attempt=2, seed=99))
    assert [f.metadata["scene"] for f in files] == [1, 2]
    assert [f.metadata["seed"] for f in files] == [7, 8]  # made by the first attempt's run
    assert json.loads((clip_ctx.state / "state.json").read_text())["pushes"] == 1


@needs_ffmpeg
def test_one_lost_clip_does_not_cost_the_others(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("one_lost")
    assert [f.metadata["scene"] for f in scene_clips(ctx)] == [1]
    assert ctx.metrics["without_clip"] == [2]
    assert "no clip for picture 2: OutOfMemoryError" in ctx.log_tail()


@needs_ffmpeg
def test_a_run_that_stops_early_hands_over_what_it_made(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("stopped_early")
    assert [f.path.name for f in scene_clips(ctx)] == ["scene_01.mp4"]
    log = ctx.log_tail()
    assert "no clip for picture 2: the run ended before it" in log
    assert "the run stopped early: RuntimeError: the GPU went away" in log


@needs_ffmpeg
@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("remote_oom", "kaggle_out_of_memory"),
        ("remote_failed", "kaggle_run_failed"),
        ("crash", "kaggle_run_failed"),
        ("bad_clip", "kaggle_bad_output"),
        ("push_error", "kaggle_push_refused"),
    ],
)
def test_a_failed_run_waits_for_you(clip_ctx, mode: str, code: str) -> None:  # type: ignore[no-untyped-def]
    """Long runs are never repeated by themselves: that would use up the week's GPU time."""
    with pytest.raises(FatalJobError) as info:
        scene_clips(clip_ctx(mode))
    assert info.value.code == code


@needs_ffmpeg
def test_every_picture_needs_its_motion_and_length(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(FatalJobError, match="2 picture\\(s\\), 1 motion\\(s\\)"):
        build_job(clip_ctx("ok", motions=MOTIONS[:1]))
    large = build_job(clip_ctx("large", size="544x960", seed=None))
    assert (large["width"], large["height"]) == (544, 960)
    assert 0 <= large["seed"] < 2**32  # a random seed is chosen and recorded


@needs_ffmpeg
def test_detailed_pictures_are_packed_smaller(clip_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("ok")
    files, size = ctx.inputs["pictures"], (480, 832)
    best = pack_pictures(ctx, str(FFMPEG), files, size, 10**7)
    total = sum(map(len, best))
    smaller = pack_pictures(ctx, str(FFMPEG), files, size, total - 1)
    assert sum(map(len, smaller)) < total
    with pytest.raises(FatalJobError) as info:
        pack_pictures(ctx, str(FFMPEG), files, size, 1000)
    assert info.value.code == "pictures_too_large"


def test_the_workflow_pins_what_it_downloads() -> None:
    config = WORKFLOW["engine_config"]
    for name, part in config["models"].items():
        assert len(part["revision"]) == 40, name  # an exact version, never "main"
        assert ("file" in part) != ("files" in part), name
    assert "diffusers==0.43.0" in config["packages"]
    limits = WORKFLOW["parameters"]["properties"]
    assert limits["seconds"]["maxItems"] == limits["motions"]["maxItems"] == 8


# -- the script that runs on Kaggle, for real (optional) ----------------------------------------

DIFFUSERS_PYTHON = os.environ.get("ACCC_TEST_DIFFUSERS_PYTHON")
#: Tiny, untrained models with the real ones' structure: the clips show noise, but every step
#: of the script runs.
TINY_MODELS = """
import sys, types
from pathlib import Path
import torch
from diffusers import AutoencoderKLWan, WanTransformer3DModel
from safetensors.torch import save_file
from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import PreTrainedTokenizerFast, UMT5Config, UMT5EncoderModel

folder = Path(sys.argv[1])
script = types.ModuleType("wan_scenes")
exec(compile(Path(sys.argv[2]).read_text(encoding="utf-8"), "run.py", "exec"), script.__dict__)
torch.manual_seed(0)
words = {w: i for i, w in enumerate(["<pad>", "</s>", "<unk>", "the", "fox", "snow", "camera"])}
tokens = Tokenizer(models.WordLevel(words, unk_token="<unk>"))
tokens.pre_tokenizer = pre_tokenizers.Whitespace()
PreTrainedTokenizerFast(
    tokenizer_object=tokens, pad_token="<pad>", eos_token="</s>", unk_token="<unk>"
).save_pretrained(folder / "text" / "tokenizer")
UMT5EncoderModel(
    UMT5Config(vocab_size=16, d_model=32, d_kv=8, d_ff=64, num_layers=2, num_heads=4)
).save_pretrained(folder / "text" / "text_encoder")
AutoencoderKLWan(
    base_dim=3, z_dim=16, dim_mult=[1, 1, 1, 1], num_res_blocks=1,
    temperal_downsample=[False, True, True],
).save_pretrained(folder / "base" / "vae")
for half in ("high", "low"):
    WanTransformer3DModel(
        patch_size=(1, 2, 2), num_attention_heads=2, attention_head_dim=12, in_channels=36,
        out_channels=16, text_dim=32, freq_dim=256, ffn_dim=32, num_layers=2,
        cross_attn_norm=True, qk_norm="rms_norm_across_heads", rope_max_seq_len=32,
    ).save_pretrained(folder / half)
enlarger, smoother = script.networks()
save_file(enlarger().state_dict(), folder / "enlarge.safetensors")
save_file(smoother().state_dict(), folder / "smooth.safetensors")
"""


@needs_ffmpeg
@pytest.mark.skipif(
    not DIFFUSERS_PYTHON,
    reason="set ACCC_TEST_DIFFUSERS_PYTHON to a Python with torch and diffusers",
)
def test_the_remote_script_makes_clips(clip_ctx, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    ctx = clip_ctx("ok", seconds=[1.0, 2.4])
    job = build_job(ctx)
    models = tmp_path / "models"
    job.update(
        packages=[], require_gpu=False, vae_precision="bfloat16",
        width=64, height=112, out_width=108, out_height=192,
        models={
            "text": {"path": str(models / "text")},
            "base": {"path": str(models / "base")},
            "high": {"path": str(models / "high")},
            "low": {"path": str(models / "low")},
            "enlarge": {"path": str(models / "enlarge.safetensors")},
            "smooth": {"path": str(models / "smooth.safetensors")},
        },
    )  # fmt: skip
    packed = pack_pictures(ctx, str(FFMPEG), ctx.inputs["pictures"], (64, 112), 10**6)
    job["picture_bytes"] = [len(data) for data in packed]
    script = tmp_path / "run.py"
    script.write_text(
        render_script(TEMPLATE.read_text(encoding="utf-8"), job, packed), encoding="utf-8"
    )
    models.mkdir()
    maker = tmp_path / "make_models.py"
    maker.write_text(TINY_MODELS, encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    env = {**os.environ, "ACCC_OUTPUT_DIR": str(out)}
    for command in ([str(maker), str(models), str(script)], [str(script)]):
        result = subprocess.run(
            [str(DIFFUSERS_PYTHON), *command],
            env=env, capture_output=True, text=True, timeout=600, check=False,
        )  # fmt: skip
        assert result.returncode == 0, result.stderr[-3000:]
    report = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert report["ok"] and report["complete"] and report["failed"] == []
    assert [(c["scene"], c["seed"], c["seconds"]) for c in report["clips"]] == [
        (1, 7, 1.0),
        (2, 8, 2.4),
    ]
    assert report["clips"][1]["frames_made"] == 41
    facts = subprocess.run(
        [str(FFPROBE), "-v", "error", "-count_frames", "-show_entries",
         "stream=nb_read_frames,width,height,r_frame_rate,color_space,color_range",
         "-of", "json", str(out / "scene_02.mp4")],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert json.loads(facts.stdout)["streams"][0] == {
        "width": 108,
        "height": 192,
        "color_range": "tv",
        "color_space": "bt709",
        "r_frame_rate": "30/1",
        "nb_read_frames": "72",
    }
