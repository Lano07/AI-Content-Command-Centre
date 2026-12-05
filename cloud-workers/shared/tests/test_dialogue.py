"""Milestone 5: dialogue narration, each line in its own voice (voice.kokoro-narration v2).

A stand-in for ``tools/kokoro/synthesize.py`` makes short tones instead of speech, so the
handler's plan (sentences, voices, pauses, timings) is tested without the Kokoro model;
``test_a_real_dialogue`` runs Kokoro itself when its model files are available.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from accc_worker.context import JobContext
from accc_worker.handlers.kokoro import narration
from accc_worker.tools import ToolConfig

REPO = Path(__file__).resolve().parents[3]
FAKE_SYNTHESIZE = """
import json, math, struct, sys, wave
from pathlib import Path

args = sys.argv
request = json.loads(Path(args[args.index("--request") + 1]).read_text(encoding="utf-8"))
out = Path(args[args.index("--out-dir") + 1])
out.mkdir(parents=True, exist_ok=True)
(out.parent / "request-seen.json").write_text(json.dumps(request), encoding="utf-8")
rate, chunks = 24000, []
for index, chunk in enumerate(request["chunks"]):
    words = len(chunk["text"].split())
    silence, speech = int(rate * 0.05), int(rate * 0.25 * words)
    def level(n):
        if silence <= n < silence + speech:
            return int(8000 * math.sin(2 * math.pi * 220 * n / rate))
        return 0
    frames = b"".join(struct.pack("<h", level(n)) for n in range(speech + 2 * silence))
    name = f"chunk_{index:03d}.wav"
    with wave.open(str(out / name), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)
    entry = {"file": name, "samples": len(frames) // 2, "phonemes": "", "voice": chunk["voice"]}
    chunks.append(entry)
    print(json.dumps({"done": index + 1, "total": len(request["chunks"])}), flush=True)
result = {"sample_rate": rate, "chunks": chunks}
(out / "result.json").write_text(json.dumps(result), encoding="utf-8")
"""


def fake_kokoro(tmp_path: Path) -> ToolConfig:
    tools, models = tmp_path / "tools", tmp_path / "models"
    folder = "Scripts" if sys.platform == "win32" else "bin"
    venv = tools / "kokoro" / ".venv" / folder
    venv.mkdir(parents=True)
    python = venv / ("python.exe" if sys.platform == "win32" else "python")
    python.symlink_to(sys.executable)
    (tools / "kokoro" / "synthesize.py").write_text(FAKE_SYNTHESIZE, encoding="utf-8")
    (models / "kokoro").mkdir(parents=True)
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        (models / "kokoro" / name).write_bytes(b"stand-in")
    return ToolConfig(tools_dir=tools, models_dir=models)


def dialogue_ctx(make_manifest, workdir: Path, tools: ToolConfig, **parameters) -> JobContext:  # type: ignore[no-untyped-def]
    workdir.mkdir(parents=True, exist_ok=True)
    manifest = make_manifest("voice.kokoro-narration", engine="kokoro", parameters=parameters)
    return JobContext(manifest=manifest, workdir=workdir, tools=tools)


LINES = [
    {"text": "Pip woke up early. The sun was shining.", "voice": "bf_emma"},
    {"text": "Good morning, Mo!", "voice": "af_bella", "speed": 1.1},
    {"text": "Morning, Pip. Shall we explore?", "voice": "am_puck"},
]


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in Python is a symlink")
def test_each_line_is_spoken_in_its_own_voice(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = fake_kokoro(tmp_path)
    ctx = dialogue_ctx(make_manifest, tmp_path / "work", tools, lines=LINES, line_pause=0.6)
    files = {f.role: f for f in narration(ctx)}
    request = json.loads((tmp_path / "work" / "request-seen.json").read_text(encoding="utf-8"))
    assert [c["voice"] for c in request["chunks"]] == [
        "bf_emma",
        "bf_emma",
        "af_bella",
        "am_puck",
        "am_puck",
    ]
    assert request["chunks"][2] == {"text": "Good morning, Mo!", "voice": "af_bella", "speed": 1.1}
    timings = json.loads(files["timings"].path.read_text(encoding="utf-8"))
    assert timings["voices"] == ["af_bella", "am_puck", "bf_emma"]
    assert [s["line"] for s in timings["sentences"]] == [0, 0, 1, 2, 2]
    lines = timings["lines"]
    assert [(line["line"], line["voice"]) for line in lines] == [
        (0, "bf_emma"),
        (1, "af_bella"),
        (2, "am_puck"),
    ]
    # Within a line, sentences are 0.35 s apart; between lines, 0.6 s (plus each chunk's silence).
    sentences = timings["sentences"]
    within = sentences[1]["start"] - sentences[0]["end"]
    between = sentences[2]["start"] - sentences[1]["end"]
    assert within == pytest.approx(0.35 + 0.1, abs=0.02)
    assert between == pytest.approx(0.6 + 0.1, abs=0.02)
    assert len(timings["words"]) == sum(len(line["text"].split()) for line in LINES)
    assert files["narration"].metadata["voices"] == ["af_bella", "am_puck", "bf_emma"]


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in Python is a symlink")
def test_plain_text_still_works_with_version_2(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = fake_kokoro(tmp_path)
    ctx = dialogue_ctx(make_manifest, tmp_path / "work", tools, text="One. Two.", voice="bm_george")
    files = {f.role: f for f in narration(ctx)}
    timings = json.loads(files["timings"].path.read_text(encoding="utf-8"))
    assert timings["voices"] == ["bm_george"] and [s["line"] for s in timings["sentences"]] == [
        0,
        0,
    ]
    assert timings["lines"] == [
        {
            "line": 0,
            "voice": "bm_george",
            "start": timings["sentences"][0]["start"],
            "end": timings["sentences"][1]["end"],
        }
    ]


KOKORO_MODELS = os.environ.get("ACCC_TEST_KOKORO_MODELS")


@pytest.mark.skipif(
    not KOKORO_MODELS or not (REPO / "tools" / "kokoro" / ".venv").is_dir(),
    reason="set ACCC_TEST_KOKORO_MODELS and run `uv run accc tools install` to test Kokoro",
)
def test_a_real_dialogue(make_manifest, tmp_path) -> None:  # type: ignore[no-untyped-def]
    tools = ToolConfig(tools_dir=REPO / "tools", models_dir=Path(str(KOKORO_MODELS)))
    ctx = dialogue_ctx(make_manifest, tmp_path / "voice", tools, lines=LINES)
    files = {f.role: f for f in narration(ctx)}
    timings = json.loads(files["timings"].path.read_text(encoding="utf-8"))
    assert [line["voice"] for line in timings["lines"]] == ["bf_emma", "af_bella", "am_puck"]
    assert files["narration"].metadata["duration_seconds"] > 4
    shutil.rmtree(tmp_path / "voice" / "speech")
