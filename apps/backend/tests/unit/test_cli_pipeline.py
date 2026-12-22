"""The moving-scenes commands turn their options into the right requests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from typer.testing import CliRunner

from accc.cli import app, pipeline

runner = CliRunner()


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def request(self, method: str, path: str, json: Any = None) -> Any:
        self.calls.append((method, path, json))
        if path.endswith("/takes"):
            return [
                {
                    "scene": 1,
                    "visual": "a red fox",
                    "chosen": "ast_1",
                    "takes": [{"asset_id": "ast_1", "take": 1, "status": "approved"}],
                    "chosen_clip": "ast_9",
                    "clips": [
                        {
                            "asset_id": "ast_9",
                            "seconds": 3.24,
                            "status": "approved",
                            "action": "the fox turns its head",
                        }
                    ],
                }
            ]
        return {
            "id": "prd_1",
            "stage": "clips_approval",
            "stage_message": "1 clip job(s) wait for your approval",
            "image_source": "sdxl",
            "narration_job_id": "job_1",
            "image_job_ids": ["job_2"],
            "clip_job_ids": ["job_3"],
            "render_job_id": None,
        }

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, json: Any) -> Any:
        return self.request("POST", path, json)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    fake = FakeApi()

    @contextmanager
    def fake_api(server: str | None = None) -> Iterator[FakeApi]:
        yield fake

    monkeypatch.setattr(pipeline, "api", fake_api)
    return fake


def test_animate_sends_scenes_actions_and_seed(client: FakeApi) -> None:
    actions = ["--action", "3=The emus sprint = fast", "--action", "1=Dust rises"]
    options = ["--scenes", "1,3-5", "--seed", "7", *actions]
    result = runner.invoke(app, ["productions", "animate", "prd_1", *options])
    assert result.exit_code == 0, result.output
    assert client.calls == [
        (
            "POST",
            "/productions/prd_1/animate",
            {
                "actions": {"3": "The emus sprint = fast", "1": "Dust rises"},
                "scenes": [1, 3, 4, 5],
                "seed": 7,
            },
        )
    ]
    assert "clip jobs: job_3" in result.output


def test_animate_without_options_means_every_scene_left(client: FakeApi) -> None:
    assert runner.invoke(app, ["productions", "animate", "prd_1"]).exit_code == 0
    assert client.calls[0][2] == {"actions": {}}


def test_takes_shows_and_chooses_clips(client: FakeApi) -> None:
    shown = runner.invoke(app, ["productions", "takes", "prd_1"])
    assert "* clip 3.2s  ast_9  [approved]  the fox turns its head" in shown.output
    options = ["--choose", "2=ast_5", "--clip", "1=still", "--clip", "2=ast_6"]
    chosen = runner.invoke(app, ["productions", "takes", "prd_1", *options])
    assert chosen.exit_code == 0, chosen.output
    assert client.calls[-1] == (
        "PUT",
        "/productions/prd_1/takes",
        {"choices": {"2": "ast_5"}, "clips": {"1": None, "2": "ast_6"}},
    )


@pytest.mark.parametrize(
    "options",
    [
        ["animate", "prd_1", "--scenes", "one"],
        ["animate", "prd_1", "--scenes", "3-"],
        ["animate", "prd_1", "--action", "the fox jumps"],
        ["takes", "prd_1", "--clip", "2"],
    ],
)
def test_unclear_options_are_refused(client: FakeApi, options: list[str]) -> None:
    result = runner.invoke(app, ["productions", *options])
    assert result.exit_code != 0 and "expects" in result.output
    assert client.calls == []


def test_ready_means_ready_for_clips_or_for_the_render() -> None:
    assert pipeline.TARGETS["ready"] == {"ready_to_render", "ready_to_animate"}
    assert "clips_failed" in pipeline.PROBLEMS
