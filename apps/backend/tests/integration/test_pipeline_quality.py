"""Visual quality: takes per scene, scene motions, style from the channel profile."""

from __future__ import annotations

import struct
import zlib
from typing import Any

from tests.conftest import sha256
from tests.integration.test_pipeline_drafts import approved_script, started_project
from tests.integration.test_pipeline_production import approve_pending, run_fake_narration

SCENES = [
    {
        "narration": "A red fox stops in a silent field.",
        "visual": "a red fox listening",
        "motion": "push_in",
    },
    {
        "narration": "Then it leaps high into the snow.",
        "visual": "a fox mid-leap",
        "motion": "pan_up",
    },
]


def tiny_png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00" + b"\xff\x00\x00" * 2 + b"\x00" + b"\x00\xff\x00" * 2)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


def sdxl_project(flow: Any, profile: dict[str, Any]) -> dict[str, Any]:
    for provider in ("local-cpu", "kaggle-free"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    project = started_project(flow)
    flow.operator.patch(f"/api/channels/{project['channel_id']}", json={"profile": profile})
    approved_script(flow, project["id"], " ".join(s["narration"] for s in SCENES))
    board = flow.agent.post(f"/api/projects/{project['id']}/storyboards", json={"scenes": SCENES})
    assert board.status_code == 201, board.text
    flow.approve(board.json()["approval_id"])
    return {"project": project, "storyboard": board.json()}


def run_fake_kaggle(flow: Any, takes: int) -> None:
    """What the Kaggle handler hands back: every take of every scene, labelled."""
    response = flow.claim_response("kaggle-worker", ["kaggle-free"], engines=["diffusers"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["workflow"]["key"] == "image.sdxl-scenes"
    assert flow.heartbeat(manifest).status_code == 200
    entries = []
    for scene in (1, 2):
        for take in range(1, takes + 1):
            name = f"scene_{scene:02d}_take_{take}.png"
            content = tiny_png() + bytes([scene, take])  # different bytes per take
            assert flow.upload(manifest, name, content, "images", "image/png").status_code == 201
            entries.append(
                {
                    "filename": name,
                    "role": "images",
                    "media_type": "image/png",
                    "sha256": sha256(content),
                    "size": len(content),
                    "metadata": {"scene": scene, "take": take, "seed": scene + 1000 * take},
                }
            )
    assert flow.complete(manifest, entries).status_code == 200


def test_takes_are_chosen_per_scene_and_rendered_with_style(flow) -> None:  # type: ignore[no-untyped-def]
    profile = {"takes": 2, "sharpen": True, "grade": "warm", "transition": "slide"}
    made = sdxl_project(flow, profile)
    assert [s["motion"] for s in made["storyboard"]["scenes"]] == ["push_in", "pan_up"]
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json={"images": "sdxl"}
    ).json()
    image_job = flow.get_job(production["image_job_ids"][0])
    assert image_job["workflow_id"] == "image.sdxl-scenes@3"
    assert image_job["parameters"]["takes"] == 2 and image_job["parameters"]["sharpen"] is True
    assert production["settings"]["job_scenes"] == [[1, 2]]

    approve_pending(flow)
    run_fake_narration(flow, word_count=14)
    run_fake_kaggle(flow, takes=2)
    approve_pending(flow)

    url = f"/api/productions/{production['id']}/takes"
    scenes = flow.agent.get(url).json()
    assert [len(s["takes"]) for s in scenes] == [2, 2]
    assert [t["take"] for t in scenes[1]["takes"]] == [1, 2]
    assert scenes[1]["chosen"] == scenes[1]["takes"][0]["asset_id"]  # take 1 until chosen

    wrong = flow.agent.put(url, json={"choices": {"1": scenes[1]["takes"][1]["asset_id"]}})
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "invalid_choice"
    second = scenes[1]["takes"][1]["asset_id"]
    chosen = flow.agent.put(url, json={"choices": {"2": second}}).json()
    assert chosen[1]["chosen"] == second

    rendered = flow.agent.post(
        f"/api/productions/{production['id']}/render", json={"grade": "cinematic"}
    ).json()
    job = flow.get_job(rendered["render_job_id"])
    assert job["workflow_id"] == "editing.vertical-short@4"
    images = [item["asset_id"] for item in job["inputs"] if item["role"] == "images"]
    assert images == [scenes[0]["takes"][0]["asset_id"], second]
    params = job["parameters"]
    assert params["scene_motions"] == ["push_in", "pan_up"]
    assert params["transition"] == "slide"  # from the channel profile
    assert params["grade"] == "cinematic"  # the request wins over the profile
    assert params["caption_style"] == "pop" and params["whoosh"] is True  # workflow defaults


def test_a_bad_style_in_the_profile_is_explained(flow) -> None:  # type: ignore[no-untyped-def]
    made = sdxl_project(flow, {"image_source": "placeholder", "grade": "sepia"})
    assert flow.operator.patch("/api/providers/mock", json={"enabled": True}).is_success
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json={}
    ).json()
    approve_pending(flow)
    run_fake_narration(flow, word_count=14)
    for _ in range(2):
        flow.run_job(flow.claim())
    approve_pending(flow)
    refused = flow.agent.post(f"/api/productions/{production['id']}/render", json={})
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "invalid_parameters"
    assert any("grade" in p for p in refused.json()["detail"]["problems"])


def test_long_scenes_get_a_pacing_notice(flow) -> None:  # type: ignore[no-untyped-def]
    project = started_project(flow)
    long_text = " ".join(["word"] * 20) + "."
    approved_script(flow, project["id"], long_text)

    def checks(**scene: str) -> dict[str, str]:
        board = flow.agent.post(
            f"/api/projects/{project['id']}/storyboards",
            json={"scenes": [{"narration": long_text, "visual": "one long shot", **scene}]},
        ).json()
        assert board["scenes"][0]["motion"] == "auto"
        return {c["code"]: c["message"] for c in board["checks"]}

    # Scenes that will move (the default for Shorts): a clip has about 5 seconds in it, and
    # what moves should be said.
    moving = checks()
    assert set(moving) == {"long_scenes", "no_action"}
    assert "over 5s" in moving["long_scenes"] and "plays slower" in moving["long_scenes"]
    assert set(checks(action="the grass sways")) == {"long_scenes"}

    # Still pictures: shorter scenes, and nothing to say about movement.
    channel = flow.operator.get("/api/channels").json()[0]
    still = {"profile": {**channel["profile"], "moving_scenes": False}}
    assert flow.operator.patch(f"/api/channels/{channel['id']}", json=still).status_code == 200
    pictures = checks()
    assert set(pictures) == {"long_scenes"}
    assert "over 4.5s" in pictures["long_scenes"] and "2-3 seconds" in pictures["long_scenes"]
