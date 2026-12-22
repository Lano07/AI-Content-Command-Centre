"""Moving scenes: pictures become clips, and the video plays the clips (ADR-037)."""

from __future__ import annotations

from typing import Any

import pytest
from tests.conftest import sha256
from tests.integration.test_editorial import MP4, run_fake_render
from tests.integration.test_pipeline_production import (
    approve_pending,
    run_fake_narration,
    storyboarded_project,
)
from tests.integration.test_pipeline_quality import SCENES, run_fake_kaggle, sdxl_project


def ready_production(flow: Any, profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """A production whose narration and pictures (two takes per scene) are approved."""
    made = sdxl_project(flow, {"takes": 2, **(profile or {})})
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json={"images": "sdxl"}
    ).json()
    approve_pending(flow)
    run_fake_narration(flow, word_count=15, seconds=6.0)
    run_fake_kaggle(flow, takes=2)
    approve_pending(flow)
    return {**made, "production": production, "url": f"/api/productions/{production['id']}"}


def run_fake_clips(flow: Any, lost: tuple[int, ...] = ()) -> dict[str, Any]:
    """What the clip handler hands back: one clip per picture, except the ``lost`` ones."""
    response = flow.claim_response("kaggle-worker", ["kaggle-free"], engines=["diffusers"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["workflow"]["key"] == "video.wan-scenes"
    assert flow.heartbeat(manifest).status_code == 200
    params, entries = manifest["parameters"], []
    for scene, (text, seconds) in enumerate(
        zip(params["motions"], params["seconds"], strict=True), start=1
    ):
        if scene in lost:
            continue
        name, content = f"scene_{scene:02d}.mp4", MP4 + text.encode()
        assert flow.upload(manifest, name, content, "clips", "video/mp4").status_code == 201
        entries.append(
            {
                "filename": name,
                "role": "clips",
                "media_type": "video/mp4",
                "sha256": sha256(content),
                "size": len(content),
                "metadata": {
                    "scene": scene,
                    "action": text,
                    "duration_seconds": seconds,
                    "seed": 7 + scene,
                },
            }
        )
    assert flow.complete(manifest, entries).status_code == 200
    return manifest


def animate(flow: Any, made: dict[str, Any], **body: Any) -> dict[str, Any]:
    response = flow.agent.post(f"{made['url']}/animate", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def stage(flow: Any, made: dict[str, Any]) -> tuple[str, str]:
    production = flow.agent.get(made["url"]).json()
    return production["stage"], production["stage_message"]


def on_the_way(flow: Any, made: dict[str, Any]) -> list[bool]:
    """Per scene: is a clip being made, or waiting for the operator's approval or review?"""
    scenes = flow.agent.get(f"{made['url']}/takes").json()
    return [scene["clip_on_its_way"] for scene in scenes]


def refusal(response: Any) -> str:
    assert response.status_code in (409, 422), response.text
    return response.json()["detail"]["code"]


def test_one_scene_is_tried_then_the_rest_and_the_video_plays_the_clips(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    assert made["production"]["settings"]["moving_scenes"] is True
    assert stage(flow, made)[0] == "ready_to_animate"
    scenes = flow.agent.get(f"{made['url']}/takes").json()
    second_take = scenes[1]["takes"][1]["asset_id"]
    flow.agent.put(f"{made['url']}/takes", json={"choices": {"2": second_take}})

    # One scene first, with its own words for the movement.
    production = animate(flow, made, scenes=[2], actions={"2": "The fox leaps high"}, seed=5)
    assert production["stage"] == "clips_approval"
    (job_id,) = production["clip_job_ids"]
    job = flow.get_job(job_id)
    assert (job["workflow_id"], job["provider_id"]) == ("video.wan-scenes@1", "kaggle-free")
    assert job["status"] == "awaiting_approval" and job["title"] == "Moving scene 2"
    assert job["parameters"]["motions"] == ["The fox leaps high. The camera slowly tilts up."]
    assert job["parameters"]["seed"] == 5
    # On screen from the second sentence to half a second after the last word, plus a margin
    # for the transition.
    assert job["parameters"]["seconds"] == [pytest.approx(3.7, abs=0.15)]
    assert [i["asset_id"] for i in job["inputs"]] == [second_take]
    busy = flow.agent.post(f"{made['url']}/animate", json={"scenes": [2]})
    assert refusal(busy) == "busy"
    assert refusal(flow.agent.post(f"{made['url']}/render", json={})) == "not_ready"

    assert on_the_way(flow, made) == [False, True]

    approve_pending(flow)
    assert stage(flow, made)[0] == "animating"
    assert on_the_way(flow, made) == [False, True]
    run_fake_clips(flow)
    assert stage(flow, made)[0] == "clips_review"
    assert on_the_way(flow, made) == [False, True]  # until the operator has watched it
    # The review card says what the clip was asked to show, to compare with what it shows.
    (review,) = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    (file,) = review["details"]["assets"]
    assert file["role"] == "clips"
    assert file["caption"] == "The fox leaps high. The camera slowly tilts up."
    approve_pending(flow)  # clips are checked by watching them: no editorial checklist
    assert on_the_way(flow, made) == [False, False]
    assert stage(flow, made) == (
        "ready_to_render",
        "1 of 2 scenes move, the others show their pictures: bring more to life, or render the "
        "video",
    )

    # Then the rest: only scene 1 is left. Without an action, its picture's description is used.
    production = animate(flow, made)
    job = flow.get_job(production["clip_job_ids"][1])
    assert job["title"] == "Moving scene 1"
    assert job["parameters"]["motions"] == [
        "a red fox listening. Gentle, natural movement. The camera slowly pushes in."
    ]
    approve_pending(flow)
    run_fake_clips(flow)
    approve_pending(flow)
    assert stage(flow, made) == ("ready_to_render", "every scene moves: render the video")
    assert refusal(flow.agent.post(f"{made['url']}/animate", json={})) == "nothing_to_animate"

    scenes = flow.agent.get(f"{made['url']}/takes").json()
    clips = [scene["chosen_clip"] for scene in scenes]
    assert scenes[1]["clips"][0]["picture_asset_id"] == second_take
    assert scenes[1]["clips"][0]["action"].startswith("The fox leaps high")
    clip = flow.agent.get(f"/api/assets/{clips[1]}").json()
    assert clip["metadata"]["provenance"]["model_id"] == "wan2.2-i2v-a14b-lightx2v"
    assert clip["metadata"]["provenance"]["helper_models"] == ["real-esrgan-x4plus", "rife-4.26"]

    rendered = flow.agent.post(f"{made['url']}/render", json={}).json()
    job = flow.get_job(rendered["render_job_id"])
    assert job["status"] == "awaiting_approval", job["policy_reasons"]
    assert job["parameters"]["scene_clips"] == [1, 2]
    inputs = [(i["role"], i["asset_id"]) for i in job["inputs"] if i["role"] in ("images", "clips")]
    assert inputs == [
        ("images", scenes[0]["chosen"]),
        ("images", second_take),
        ("clips", clips[0]),
        ("clips", clips[1]),
    ]
    assert refusal(flow.agent.post(f"{made['url']}/animate", json={"scenes": [1]})) == "busy"


def animated_production(flow: Any) -> dict[str, Any]:
    """A production with an approved clip for both scenes."""
    made = ready_production(flow)
    animate(flow, made)
    approve_pending(flow)
    run_fake_clips(flow)
    approve_pending(flow)
    return made


def test_a_scene_can_keep_its_picture_or_change_it(flow) -> None:  # type: ignore[no-untyped-def]
    made = animated_production(flow)
    url = f"{made['url']}/takes"
    before = flow.agent.get(url).json()
    assert all(scene["chosen_clip"] for scene in before)

    # The still picture for scene 1, and back again.
    after = flow.agent.put(url, json={"clips": {"1": None}}).json()
    assert after[0]["chosen_clip"] is None and after[1]["chosen_clip"]
    assert refusal(flow.agent.post(f"{made['url']}/animate", json={})) == "nothing_to_animate"
    clip = before[0]["clips"][0]["asset_id"]
    assert flow.agent.put(url, json={"clips": {"1": clip}}).json()[0]["chosen_clip"] == clip

    # Another picture for scene 2: the clip of the old one no longer fits.
    other = before[1]["takes"][1]["asset_id"]
    after = flow.agent.put(url, json={"choices": {"2": other}}).json()
    assert after[1]["chosen"] == other and after[1]["chosen_clip"] is None
    assert stage(flow, made)[1].startswith("1 of 2 scenes move")
    job_id = flow.agent.post(f"{made['url']}/render", json={}).json()["render_job_id"]
    assert flow.get_job(job_id)["parameters"]["scene_clips"] == [1, 0]

    old_clip = before[1]["clips"][0]["asset_id"]  # made from the take that is no longer used
    for wrong in (
        {"clips": {"9": None}},
        {"clips": {"2": clip}},
        {"clips": {"2": old_clip}},
        {"choices": {"0": other}},
    ):
        assert refusal(flow.agent.put(url, json=wrong)) == "invalid_choice"
    assert flow.agent.get(url).json() == after  # a refused choice changes nothing


def test_a_clip_is_chosen_together_with_its_picture(flow) -> None:  # type: ignore[no-untyped-def]
    made = animated_production(flow)
    url = f"{made['url']}/takes"
    scene = flow.agent.get(url).json()[1]
    first, other = (take["asset_id"] for take in scene["takes"])
    clip = scene["clips"][0]["asset_id"]
    flow.agent.put(url, json={"choices": {"2": other}})
    both = {"choices": {"2": first}, "clips": {"2": clip}}
    scene = flow.agent.put(url, json=both).json()[1]
    assert (scene["chosen"], scene["chosen_clip"]) == (first, clip)


def test_a_scene_made_again_plays_its_newest_clip(flow) -> None:  # type: ignore[no-untyped-def]
    made = animated_production(flow)
    url = f"{made['url']}/takes"
    first = flow.agent.get(url).json()[0]["chosen_clip"]
    flow.agent.put(url, json={"clips": {"1": first}})
    animate(flow, made, scenes=[1], actions={"1": "The fox shakes off the snow"})
    approve_pending(flow)
    run_fake_clips(flow)
    scene = flow.agent.get(url).json()[0]
    assert [c["status"] for c in scene["clips"]] == ["pending_review", "approved"]
    assert scene["chosen_clip"] == first  # the old one, until the new one is approved
    approve_pending(flow)
    scene = flow.agent.get(url).json()[0]
    assert scene["chosen_clip"] == scene["clips"][0]["asset_id"] != first


def test_rejected_and_lost_clips_leave_the_picture(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    animate(flow, made)
    approve_pending(flow)
    run_fake_clips(flow, lost=(2,))
    (review,) = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    assert review["action"] == "accept_result"
    flow.decide(review["id"], "reject")
    assert stage(flow, made) == (
        "ready_to_render",
        "0 of 2 scenes move, the others show their pictures: bring more to life, or render the "
        "video",
    )
    rendered = flow.agent.post(f"{made['url']}/render", json={}).json()
    job = flow.get_job(rendered["render_job_id"])
    assert "scene_clips" not in job["parameters"]
    assert not [i for i in job["inputs"] if i["role"] == "clips"]


def test_a_failed_run_is_explained_and_does_not_stop_the_video(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    animate(flow, made)
    approve_pending(flow)
    manifest = flow.claim_response("kaggle-worker", ["kaggle-free"], engines=["diffusers"]).json()
    flow.fail(manifest, code="kaggle_out_of_memory", retryable=False)
    name, message = stage(flow, made)
    assert name == "clips_failed" and "scene(s) 1, 2" in message
    flow.agent.put(f"{made['url']}/takes", json={"clips": {"1": None, "2": None}})
    assert stage(flow, made)[0] == "ready_to_render"
    assert flow.agent.post(f"{made['url']}/render", json={}).status_code == 200


def test_new_clips_after_a_rejected_video(flow) -> None:  # type: ignore[no-untyped-def]
    made = animated_production(flow)
    flow.agent.post(f"{made['url']}/render", json={})
    approve_pending(flow)
    run_fake_render(flow)
    assert stage(flow, made)[0] == "video_review"
    (review,) = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    flow.decide(review["id"], "reject")
    assert stage(flow, made)[0] == "video_rejected"
    animate(flow, made, scenes=[1])
    assert stage(flow, made)[0] == "clips_approval"
    approve_pending(flow)
    run_fake_clips(flow)
    approve_pending(flow)
    assert stage(flow, made)[0] == "ready_to_render"


def finish(flow: Any, made: dict[str, Any]) -> str:
    """Render, complete the checklist and approve the video; returns the video's id."""
    production = flow.agent.post(f"{made['url']}/render", json={}).json()
    approve_pending(flow)
    run_fake_render(flow)
    # The operator's review comes first: until then nothing changes behind the video.
    waiting = flow.agent.post(f"{made['url']}/animate", json={"scenes": [1]})
    assert refusal(waiting) == "busy" and "waits for your review" in waiting.text
    assets = flow.agent.get("/api/assets", params={"job_id": production["render_job_id"]}).json()
    video = next(asset["id"] for asset in assets if asset["role"] == "video")
    url = f"/api/assets/{video}/editorial"
    manual = [i["key"] for i in flow.agent.get(url).json()["items"] if i["kind"] == "manual"]
    flow.operator.put(url, json={"answers": dict.fromkeys(manual, True), "synthetic_media": True})
    assert approve_pending(flow) == 1
    assert stage(flow, made)[0] == "done"
    return video


def test_a_finished_short_gets_a_second_version_that_moves(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow, {"moving_scenes": False})
    first = finish(flow, made)
    refused = flow.agent.post(f"{made['url']}/animate", json={})
    assert refusal(refused) == "finished" and "produce the storyboard again" in refused.text

    # The same script, with scenes that say what moves.
    scenes = [{**scene, "action": "The fox moves"} for scene in SCENES]
    project_url = f"/api/projects/{made['project']['id']}"
    board = flow.agent.post(f"{project_url}/storyboards", json={"scenes": scenes}).json()
    assert board["version"] == 2
    flow.approve(board["approval_id"])
    production = flow.agent.post(
        f"/api/storyboards/{board['id']}/produce", json={"images": "sdxl", "moving_scenes": True}
    ).json()
    approve_pending(flow)
    run_fake_narration(flow, word_count=15, seconds=6.0)
    run_fake_kaggle(flow, takes=2)
    approve_pending(flow)
    second = {**made, "production": production, "url": f"/api/productions/{production['id']}"}
    assert stage(flow, second)[0] == "ready_to_animate"
    animate(flow, second)
    approve_pending(flow)
    run_fake_clips(flow)
    approve_pending(flow)
    video = finish(flow, second)

    # The first video is still there, approved, for whoever prefers it.
    assert stage(flow, made)[0] == "superseded"
    listed = flow.agent.get("/api/assets", params={"project_id": made["project"]["id"]}).json()
    videos = {asset["id"]: asset["status"] for asset in listed if asset["role"] == "video"}
    assert videos == {first: "approved", video: "approved"}


def test_clips_are_ingredients_not_finished_videos(flow) -> None:  # type: ignore[no-untyped-def]
    made = animated_production(flow)
    clip = flow.agent.get(f"{made['url']}/takes").json()[0]["chosen_clip"]
    project_id = made["project"]["id"]
    upload = flow.agent.post("/api/uploads", json={"asset_id": clip, "title": "Not a video"})
    assert upload.status_code in (409, 422), upload.text
    assert flow.agent.get(f"/api/assets/{clip}/editorial").status_code in (404, 409, 422)
    listed = flow.agent.get("/api/assets", params={"project_id": project_id, "role": "clips"})
    assert len(listed.json()) == 2
    videos = flow.agent.get("/api/assets", params={"project_id": project_id, "role": "video"})
    assert videos.json() == []


def test_what_cannot_move_is_explained(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    url = f"{made['url']}/animate"
    assert refusal(flow.agent.post(url, json={"scenes": [3]})) == "invalid_scene"
    stray = {"scenes": [1], "actions": {"2": "The fox jumps"}}
    assert refusal(flow.agent.post(url, json=stray)) == "invalid_scene"


def test_channels_and_requests_choose_still_pictures(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow, {"moving_scenes": False})
    assert made["production"]["settings"]["moving_scenes"] is False
    assert stage(flow, made)[0] == "ready_to_render"
    # Asking for one anyway still works.
    assert animate(flow, made, scenes=[1])["stage"] == "clips_approval"


def test_clips_wait_for_the_narration_and_real_pictures(flow) -> None:  # type: ignore[no-untyped-def]
    for provider in ("local-cpu", "mock"):
        flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True})
    board = storyboarded_project(flow, SCENES)["storyboard"]
    production = flow.agent.post(
        f"/api/storyboards/{board['id']}/produce", json={"images": "placeholder"}
    ).json()
    assert production["settings"]["moving_scenes"] is False
    url = f"/api/productions/{production['id']}/animate"
    assert refusal(flow.agent.post(url, json={})) == "placeholder_pictures"


def test_clips_need_approved_narration(flow) -> None:  # type: ignore[no-untyped-def]
    made = sdxl_project(flow, {})
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json={"images": "sdxl"}
    ).json()
    url = f"/api/productions/{production['id']}/animate"
    assert refusal(flow.agent.post(url, json={})) == "not_ready"


# -- a provider that is switched off ------------------------------------------------------------

SWITCHED_OFF = (
    "provider 'kaggle-free' is switched off (the operator can switch it on on the Providers page)"
)


def switch_kaggle(flow: Any, on: bool) -> None:
    done = flow.operator.patch("/api/providers/kaggle-free", json={"enabled": on})
    assert done.status_code == 200, done.text


def test_producing_while_kaggle_is_off_says_what_to_do(flow) -> None:  # type: ignore[no-untyped-def]
    made = sdxl_project(flow, {"takes": 2})
    url = f"/api/storyboards/{made['storyboard']['id']}/produce"
    switch_kaggle(flow, False)
    first = flow.agent.post(url, json={"images": "sdxl"}).json()
    assert (first["stage"], first["stage_message"]) == (
        "blocked",
        f"1 job(s) refused: {SWITCHED_OFF}. Put that right, then produce again",
    )

    switch_kaggle(flow, True)
    second = flow.agent.post(url, json={"images": "sdxl"}).json()
    assert second["stage"] == "awaiting_approval"
    # Only the new production asks for approval: the first one's narration was withdrawn.
    old = flow.get_job(first["narration_job_id"])
    assert (old["status"], old["cancel_reason"]) == ("cancelled", "replaced by a newer production")
    waiting = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    assert sorted(a["subject_id"] for a in waiting) == sorted(
        [second["narration_job_id"], *second["image_job_ids"]]
    )


def test_a_replaced_production_keeps_its_finished_work(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    clip_job = animate(flow, made)["clip_job_ids"][0]
    flow.agent.post(f"/api/storyboards/{made['storyboard']['id']}/produce", json={"images": "sdxl"})
    assert flow.get_job(clip_job)["status"] == "cancelled"
    assert flow.get_job(made["production"]["narration_job_id"])["status"] == "completed"


def test_clips_and_renders_say_why_they_were_refused(flow) -> None:  # type: ignore[no-untyped-def]
    made = ready_production(flow)
    switch_kaggle(flow, False)
    animate(flow, made)
    assert stage(flow, made) == (
        "clips_failed",
        f"no clip was made for scene(s) 1, 2: {SWITCHED_OFF}. Put that right and bring them to "
        "life again, or render the video with their pictures",
    )
    # The still pictures are the way out, unless rendering itself is switched off.
    flow.operator.patch("/api/providers/local-cpu", json={"enabled": False})
    assert flow.agent.post(f"{made['url']}/render", json={}).status_code == 200
    assert stage(flow, made) == (
        "render_failed",
        f"the render was refused: {SWITCHED_OFF.replace('kaggle-free', 'local-cpu')}",
    )
