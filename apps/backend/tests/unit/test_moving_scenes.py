"""What the video model is told about a scene (ADR-037)."""

from __future__ import annotations

import pytest

from accc.services.moving_scenes import CAMERA_MOVES, movement


@pytest.mark.parametrize(
    ("scene", "told"),
    [
        (
            {"action": "The emu lifts its head", "motion": "push_in"},
            "The emu lifts its head. The camera slowly pushes in.",
        ),
        ({"action": "Dust drifts past.", "motion": "auto"}, "Dust drifts past."),
        # A running animal leaves the picture unless the camera goes along: the writer's
        # sentence about the camera takes the place of the scene's own move.
        (
            {"action": "The emus run. The camera follows them.", "motion": "pan_right"},
            "The emus run. The camera follows them.",
        ),
        ({"action": "", "motion": "still"}, "Two emus. Gentle, natural movement. {still}"),
    ],
)
def test_the_scenes_action_and_camera_become_one_text(scene: dict[str, str], told: str) -> None:
    assert movement({"visual": "Two emus.", **scene}) == told.format(**CAMERA_MOVES)


def test_a_text_for_one_run_replaces_the_storyboards() -> None:
    scene = {"visual": "Two emus", "action": "The emus run", "motion": "pan_left"}
    assert movement(scene, "They stop") == "They stop. The camera slowly pans left."
