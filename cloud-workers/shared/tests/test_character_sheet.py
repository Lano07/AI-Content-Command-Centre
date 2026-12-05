"""Milestone 5: character pose sheets on Kaggle, and how their poses are cut out (ADR-034).

The cut-out code in ``remote/character_sheet.py`` uses the standard library only, so it is
tested here on synthetic pictures; the handler is tested against the stand-in Kaggle CLI.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from accc_worker.context import JobContext
from accc_worker.handlers.kaggle import SHEET_TEMPLATE, build_sheet_job, character_sheets
from accc_worker.kaggle import render_script
from accc_worker.protocol import JobManifest
from accc_worker.tools import ToolConfig

REPO = Path(__file__).resolve().parents[3]
FAKE = Path(__file__).parent / "fixtures" / "fake_kaggle.py"
WORKFLOW = json.loads((REPO / "workflows" / "image" / "character-sheet.v1.json").read_text("utf-8"))
WHITE, INK, ORANGE = (255, 255, 255), (25, 20, 30), (240, 140, 30)


def load_remote() -> ModuleType:
    spec = importlib.util.spec_from_file_location("character_sheet", SHEET_TEMPLATE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sheet = load_remote()


class Canvas:
    """A tiny RGB picture to draw test figures on."""

    def __init__(self, width: int, height: int, background: tuple[int, int, int] = WHITE):
        self.width, self.height = width, height
        self.pixels = bytearray(bytes(background) * (width * height))

    def fill(self, x0: int, y0: int, x1: int, y1: int, colour: tuple[int, int, int]) -> None:
        for y in range(y0, y1):
            for x in range(x0, x1):
                i = (y * self.width + x) * 3
                self.pixels[i : i + 3] = bytes(colour)

    def figure(self, x0: int, y0: int, x1: int, y1: int) -> None:
        """An outlined figure: dark outline, white upper half (eyes), orange lower half."""
        self.fill(x0, y0, x1, y1, INK)
        middle = (y0 + y1) // 2
        self.fill(x0 + 2, y0 + 2, x1 - 2, middle, WHITE)
        self.fill(x0 + 2, middle, x1 - 2, y1 - 2, ORANGE)

    @property
    def rgb(self) -> bytes:
        return bytes(self.pixels)


def test_the_background_is_flood_filled_from_the_edge() -> None:
    canvas = Canvas(60, 40, background=(250, 251, 249))
    canvas.figure(10, 8, 30, 32)
    mask = sheet.background_mask(canvas.rgb, 60, 40)
    assert mask[0] == 1 and mask[59] == 1  # the corners are background
    inside_white = 12 * 60 + 15  # in the figure's white upper half, enclosed by its outline
    assert mask[inside_white] == 0
    assert mask[30 * 60 + 15] == 0  # orange lower half
    assert mask[20 * 60 + 45] == 1  # empty space to the right
    assert sheet.edge_colour(canvas.rgb, 60, 40) == (250, 251, 249)


def test_near_mask_compares_every_channel() -> None:
    rgb = bytes([255, 255, 255, 200, 255, 255, 255, 255, 216])
    assert sheet.near_mask(rgb, (255, 255, 255), 40) == bytes([1, 0, 1])


def test_figures_are_found_left_to_right_and_specks_ignored() -> None:
    canvas = Canvas(300, 120)
    canvas.figure(20, 10, 80, 110)
    canvas.figure(120, 30, 170, 110)
    canvas.figure(210, 0, 280, 100)  # touches the top edge
    canvas.fill(100, 60, 101, 61, INK)  # a stray dot between two figures
    mask, figures = sheet.cut_out_plan(canvas.rgb, 300, 120)
    assert [f["box"] for f in figures] == [
        [20, 10, 80, 110],
        [120, 30, 170, 110],
        [210, 0, 280, 100],
    ]
    assert [f["touches_edge"] for f in figures] == [False, False, True]
    assert all(f["coverage"] == 1.0 for f in figures)  # solid rectangles fill their boxes
    assert len(mask) == 300 * 120


def test_close_parts_join_and_narrow_runs_drop() -> None:
    counts = [0] * 10 + [50] * 40 + [0] * 3 + [50] * 30 + [0] * 40 + [50] * 5 + [0] * 10
    runs = sheet.segments(counts, height=100, min_gap=5, min_width=10)
    assert runs == [(10, 83)]  # a 3-column gap joins two parts; the 5-column run is a speck


def test_an_empty_sheet_has_no_figures() -> None:
    canvas = Canvas(50, 30)
    mask, figures = sheet.cut_out_plan(canvas.rgb, 50, 30)
    assert figures == [] and set(mask) == {1}


def test_the_prompt_lists_the_poses_in_order() -> None:
    job = {"poses": ["standing", "waving"], "character": "a round blue robot", "style": "flat"}
    prompt = sheet.prompt_for(job)
    assert "shown 2 times side by side" in prompt and "1: standing; 2: waving" in prompt
    assert "a round blue robot" in prompt and "plain pure white background" in prompt


# -- the handler ------------------------------------------------------------------------------


def sheet_manifest(manifest_data, **params: Any) -> JobManifest:  # type: ignore[no-untyped-def]
    data = manifest_data("image.character-sheet", engine="diffusers")
    data["provider_id"] = "kaggle-free"
    data["workflow"]["engine_config"] = WORKFLOW["engine_config"]
    data["parameters"] = {
        "character": "a small round blue robot with a yellow antenna",
        "poses": ["standing and smiling", "waving hello", "surprised"],
        **params,
    }
    data["outputs"] = WORKFLOW["outputs"]
    return JobManifest.from_dict(data)


@pytest.fixture
def sheet_ctx(manifest_data, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    state = tmp_path / "kaggle-state"
    state.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_STATE", str(state))
    monkeypatch.setenv("ACCC_KAGGLE_POLL_SECONDS", "0.01")
    tools = ToolConfig(kaggle_command=(sys.executable, str(FAKE)), kaggle_username="tester")

    def make(mode: str = "ok", **params: Any) -> JobContext:
        monkeypatch.setenv("FAKE_KAGGLE_MODE", mode)
        workdir = tmp_path / f"work-{mode}"
        workdir.mkdir()
        manifest = sheet_manifest(manifest_data, **params)
        return JobContext(manifest=manifest, workdir=workdir, tools=tools)

    make.state = state  # type: ignore[attr-defined]
    return make


def test_the_sheet_size_follows_the_number_of_poses(sheet_ctx) -> None:  # type: ignore[no-untyped-def]
    job = build_sheet_job(sheet_ctx(seed=7, style="crayon"))
    assert (job["width"], job["height"], job["seed"], job["style"]) == (1344, 768, 7, "crayon")
    assert (job["takes"], job["steps"], job["guidance"], job["sharpen"]) == (2, 30, 7.0, True)
    two = build_sheet_job(sheet_ctx("two", poses=["a", "b"]))
    four = build_sheet_job(sheet_ctx("four", poses=["a", "b", "c", "d"]))
    assert (two["width"], two["height"]) == (1216, 832)
    assert (four["width"], four["height"]) == (1536, 640)


def test_the_remote_script_carries_the_job_once() -> None:
    job = {"job_id": "job_1", "attempt": 1, "poses": ['quotes " survive', "b"]}
    script = render_script(SHEET_TEMPLATE.read_text(encoding="utf-8"), job)
    compile(script, "run.py", "exec")
    encoded = re.search(r'b64decode\("([A-Za-z0-9+/=]+)"\)', script)
    assert encoded and json.loads(base64.b64decode(encoded.group(1))) == job


def test_pose_sheets_come_back_with_their_cut_outs(sheet_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = sheet_ctx(takes=2)
    files = character_sheets(ctx)
    sheets = [f for f in files if f.role == "sheet"]
    poses = [f for f in files if f.role == "character"]
    assert [f.path.name for f in sheets] == ["sheet_take_1.png", "sheet_take_2.png"]
    assert len(poses) == 6 and all(f.media_type == "image/png" for f in files)
    first = poses[0].metadata
    assert (first["take"], first["pose"], first["hint"]) == (1, 1, "standing and smiling")
    assert ctx.metrics["figures_found"] == [3, 3]
    pushed = json.loads((sheet_ctx.state / "state.json").read_text())
    assert pushed["metadata"]["id"] == "tester/accc-character-sheets"
    assert pushed["job"]["poses"] == ["standing and smiling", "waving hello", "surprised"]


def test_a_sheet_with_a_missing_figure_is_reported(sheet_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = sheet_ctx("missing_pose", takes=1)
    files = character_sheets(ctx)
    poses = [f for f in files if f.role == "character"]
    assert len(poses) == 2 and all(f.metadata["hint"] == "" for f in poses)
    assert ctx.metrics["figures_found"] == [2]
