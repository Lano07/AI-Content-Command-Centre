"""Kids episodes: characters cast in storyboards, dialogue and the animated render (M5)."""

from __future__ import annotations

from typing import Any

from tests.conftest import Flow
from tests.integration.test_characters import designed_character, kids_channel, version_body
from tests.integration.test_pipeline_drafts import approved_script
from tests.integration.test_pipeline_production import approve_pending, run_fake_narration

LINES = [
    "Pip found a shiny pebble by the pond.",
    "Look, Mo! It sparkles like a star!",
    "Wow, Pip. Shall we show the ducks?",
]


def approved_character(flow: Flow, channel_id: str, name: str, voice: str) -> dict[str, Any]:
    made = designed_character(flow, channel_id, name)
    body = version_body(made["cut_outs"], voice={"voice": voice, "speed": 1.0})
    version = flow.agent.post(f"/api/characters/{made['id']}/versions", json=body).json()
    flow.approve(version["approval_id"])
    return made


def episode_project(flow: Flow) -> dict[str, Any]:
    profile = {"format": "episode", "aspect": "landscape", "image_source": "placeholder"}
    channel = kids_channel(flow)
    flow.operator.patch(f"/api/channels/{channel['id']}", json={"profile": profile})
    pip = approved_character(flow, channel["id"], "Pip", "af_bella")
    mo = approved_character(flow, channel["id"], "Mo", "am_puck")
    request = flow.operator.post(
        "/api/requests",
        json={"channel_id": channel["id"], "title": "The shiny pebble", "brief": "Sharing"},
    ).json()
    project = flow.agent.post(f"/api/requests/{request['id']}/start").json()
    approved_script(flow, project["id"], " ".join(LINES))
    return {"channel": channel, "pip": pip, "mo": mo, "project": project}


def scenes(pip: str, mo: str) -> list[dict[str, Any]]:
    return [
        {
            "narration": LINES[0],
            "visual": "a sunny pond with reeds and lily pads",
            "cast": [
                {"character_id": pip, "pose": "standing", "position": "left", "enter": "slide"}
            ],
        },
        {
            "narration": LINES[1],
            "visual": "the pond's edge, a pebble glinting",
            "speaker": pip,
            "cast": [
                {"character_id": pip, "pose": "waving", "position": "left"},
                {"character_id": mo, "pose": "standing", "position": "right", "flip": True},
            ],
        },
        {
            "narration": LINES[2],
            "visual": "ducks on the water",
            "speaker": mo,
            "cast": [
                {"character_id": pip, "pose": "standing", "position": "left"},
                {"character_id": mo, "pose": "surprised", "position": "right", "enter": "pop"},
            ],
        },
    ]


def test_a_kids_episode_casts_characters_and_gives_them_voices(flow: Flow) -> None:
    for provider in ("local-cpu", "mock"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    made = episode_project(flow)
    project, pip, mo = made["project"], made["pip"]["id"], made["mo"]["id"]
    assert project["format"] == "episode"
    url = f"/api/projects/{project['id']}/storyboards"

    # The cast is checked against the channel's approved characters and their poses.
    bad_pose = scenes(pip, mo)
    bad_pose[0]["cast"][0]["pose"] = "dancing"
    refused = flow.agent.post(url, json={"scenes": bad_pose})
    assert refused.status_code == 422 and "no pose 'dancing'" in refused.json()["detail"]["message"]
    crowded = scenes(pip, mo)
    crowded[1]["cast"][1]["position"] = "left"
    assert flow.agent.post(url, json={"scenes": crowded}).json()["detail"]["code"] == "invalid_cast"
    stranger = flow.agent.post(
        "/api/characters",
        json={
            "channel_id": flow.channel()["id"],
            "name": "Zed",
            "description": "a tall green giraffe",
        },
    ).json()
    outsider = scenes(pip, mo)
    outsider[2]["speaker"] = stranger["id"]
    assert (
        flow.agent.post(url, json={"scenes": outsider}).json()["detail"]["code"] == "invalid_cast"
    )

    storyboard = flow.agent.post(url, json={"scenes": scenes(pip, mo)}).json()
    second = storyboard["scenes"][1]
    assert (second["speaker"], second["speaker_name"]) == (pip, "Pip")
    assert [c["character"] for c in second["cast"]] == ["Pip", "Mo"]
    assert second["cast"][1] == {
        "character_id": mo,
        "character": "Mo",
        "version": 1,
        "pose": "standing",
        "position": "right",
        "enter": "none",
        "scale": 1.0,
        "flip": True,
    }
    assert all(c["code"] != "long_scenes" for c in storyboard["checks"])  # not a Short
    flow.approve(storyboard["approval_id"])

    production = flow.agent.post(
        f"/api/storyboards/{storyboard['id']}/produce", json={"voice": "bf_emma"}
    ).json()
    jobs = {
        j["workflow_id"].split("@")[0]: j
        for j in flow.agent.get("/api/jobs", params={"project_id": project["id"]}).json()
    }
    narration = flow.get_job(production["narration_job_id"])
    assert narration["workflow_id"] == "voice.kokoro-narration@2"
    assert narration["parameters"]["lines"] == [
        {"text": LINES[0], "voice": "bf_emma"},  # the narrator
        {"text": LINES[1], "voice": "af_bella", "speed": 1.0},  # Pip
        {"text": LINES[2], "voice": "am_puck", "speed": 1.0},  # Mo
    ]
    first_image = flow.get_job(production["image_job_ids"][0])
    assert (
        first_image["parameters"]["width"] == 1920 and first_image["parameters"]["height"] == 1080
    )
    assert first_image["parameters"]["prompt"].endswith(
        "empty setting with no people or characters"
    )
    assert "mock.placeholder-image" in jobs
    cut_outs = flow.agent.get(
        "/api/assets", params={"project_id": project["id"], "status": "approved"}
    ).json()
    copied = [a for a in cut_outs if a["role"] == "character"]
    assert sorted(a["metadata"]["character"] for a in copied) == ["Mo"] * 3 + ["Pip"] * 3

    approve_pending(flow)
    run_fake_narration(flow, word_count=sum(len(line.split()) for line in LINES))
    for _ in range(3):
        flow.run_job(flow.claim())
    approve_pending(flow)  # review the narration and the backgrounds

    production = flow.agent.post(f"/api/productions/{production['id']}/render", json={}).json()
    render = flow.get_job(production["render_job_id"])
    assert (
        render["workflow_id"] == "editing.animated-episode@1"
        and render["title"] == "Episode (storyboard v1)"
    )
    roles = [i["role"] for i in render["inputs"]]
    assert roles.count("backgrounds") == 3 and roles.count("characters") == 4
    assert render["parameters"]["aspect"] == "landscape"
    cast = render["parameters"]["scene_cast"]
    assert cast[0] == [
        {
            "character": 0,
            "position": "left",
            "enter": "slide",
            "speaking": False,
            "scale": 1.0,
            "flip": False,
        }
    ]
    assert [m["speaking"] for m in cast[1]] == [True, False]  # Pip speaks scene 2
    assert [m["speaking"] for m in cast[2]] == [False, True]  # Mo speaks scene 3
    assert cast[2][0]["character"] == 0  # Pip standing again: the same picture
    assert render["parameters"]["scene_words"] == [len(line.split()) for line in LINES]


def test_kids_videos_have_more_to_confirm(flow: Flow) -> None:
    from tests.integration.test_editorial import finished_video

    made = finished_video(flow)
    channel_id = made["project"]["channel_id"]
    url = f"/api/assets/{made['video']['id']}/editorial"
    general = [i["key"] for i in flow.agent.get(url).json()["items"] if i["kind"] == "manual"]
    assert "kids_safe" not in general
    flow.operator.patch(f"/api/channels/{channel_id}", json={"audience": "made_for_kids"})
    state = flow.agent.get(url).json()
    kids = [i["key"] for i in state["items"] if i["kind"] == "manual"]
    assert kids[-5:] == ["kids_safe", "kids_no_promotion", "kids_kind", "kids_clear", "kids_honest"]
    ordinary = dict.fromkeys(general, True)
    partly = flow.operator.put(url, json={"answers": ordinary, "synthetic_media": False}).json()
    assert not partly["complete"] and len(partly["missing"]) == 5
    done = flow.operator.put(url, json={"answers": dict.fromkeys(kids, True)}).json()
    assert done["complete"]
