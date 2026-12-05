"""Productions: an approved storyboard becomes narration, scene images and a render job."""

from __future__ import annotations

import io
import json
import wave
from typing import Any

from tests.conftest import sha256
from tests.integration.test_pipeline_drafts import SCENES, SCRIPT, approved_script, started_project


def wav_bytes(seconds: float = 1.0, rate: int = 24000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(int(seconds * rate) * 2))
    return buffer.getvalue()


def storyboarded_project(flow: Any, scenes: list[dict[str, str]] = SCENES) -> dict[str, Any]:
    """A started project with an approved script and an approved storyboard."""
    project = started_project(flow)
    script_body = " ".join(scene["narration"] for scene in scenes)
    approved_script(flow, project["id"], script_body)
    storyboard = flow.agent.post(
        f"/api/projects/{project['id']}/storyboards",
        json={"style": "watercolour", "scenes": scenes},
    ).json()
    flow.approve(storyboard["approval_id"])
    return {"project": project, "storyboard": storyboard}


def approve_pending(flow: Any) -> int:
    pending = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    for approval in pending:
        flow.approve(approval["id"])
    return len(pending)


def run_fake_narration(flow: Any, word_count: int, seconds: float = 9.5) -> None:
    """Do what the Kokoro worker does, with stand-in files."""
    response = flow.claim_response("cpu-worker", ["local-cpu"], engines=["kokoro"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["workflow"]["key"] == "voice.kokoro-narration"
    words = [{"text": f"w{i}", "start": i * 0.4, "end": i * 0.4 + 0.3} for i in range(word_count)]
    files = [
        ("narration.wav", wav_bytes(), "narration", "audio/wav", {"duration_seconds": seconds}),
        (
            "captions.srt",
            b"1\n00:00:00,000 --> 00:00:01,000\nA red fox\n",
            "captions",
            "application/x-subrip",
            {},
        ),
        (
            "timings.json",
            json.dumps({"words": words}).encode(),
            "timings",
            "application/json",
            {"words": word_count},
        ),
    ]
    assert flow.heartbeat(manifest).status_code == 200
    entries = []
    for name, content, role, media_type, metadata in files:
        assert flow.upload(manifest, name, content, role, media_type).status_code == 201
        entries.append(
            {
                "filename": name,
                "role": role,
                "media_type": media_type,
                "sha256": sha256(content),
                "size": len(content),
                "metadata": metadata,
            }
        )
    assert flow.complete(manifest, entries).status_code == 200


def test_a_production_from_storyboard_to_render_job(flow) -> None:  # type: ignore[no-untyped-def]
    for provider in ("local-cpu", "mock"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    made = storyboarded_project(flow)
    project, storyboard = made["project"], made["storyboard"]

    response = flow.agent.post(
        f"/api/storyboards/{storyboard['id']}/produce", json={"images": "placeholder"}
    )
    assert response.status_code == 201, response.text
    production = response.json()
    assert production["stage"] == "awaiting_approval"
    assert len(production["image_job_ids"]) == 3 and production["narration_job_id"]
    narration_job = flow.get_job(production["narration_job_id"])
    assert narration_job["parameters"]["text"] == SCRIPT
    first_image = flow.get_job(production["image_job_ids"][0])
    assert first_image["title"] == "Scene 1 (placeholder)"
    assert first_image["parameters"]["prompt"] == "a red fox listening"

    # Rendering needs approved results first.
    early = flow.agent.post(f"/api/productions/{production['id']}/render", json={})
    assert early.status_code == 409 and early.json()["detail"]["code"] == "not_ready"

    assert approve_pending(flow) == 4  # narration + 3 images
    run_fake_narration(flow, word_count=23)
    for _ in range(3):
        flow.run_job(flow.claim())
    production = flow.agent.get(f"/api/productions/{production['id']}").json()
    assert production["stage"] == "results_review"
    assert approve_pending(flow) == 4  # each job's results
    production = flow.agent.get(f"/api/productions/{production['id']}").json()
    assert production["stage"] == "ready_to_render"

    response = flow.agent.post(f"/api/productions/{production['id']}/render", json={})
    assert response.status_code == 200, response.text
    production = response.json()
    assert production["stage"] == "render_approval"
    job = flow.get_job(production["render_job_id"])
    assert job["workflow_id"] == "editing.vertical-short@3"
    assert job["parameters"]["scene_words"] == [9, 5, 9]
    assert job["parameters"]["max_duration_seconds"] == 12  # 9.5 s of narration, rounded up + 2
    roles = [item["role"] for item in job["inputs"]]
    assert roles == ["images", "images", "images", "narration", "timings", "captions"]
    # The images follow the scenes: image i comes from scene i's job.
    image_jobs = [
        flow.agent.get(f"/api/assets/{item['asset_id']}").json()["job_id"]
        for item in job["inputs"][:3]
    ]
    assert image_jobs == production["image_job_ids"]

    again = flow.agent.post(f"/api/productions/{production['id']}/render", json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "busy"
    detail = flow.agent.get(f"/api/projects/{project['id']}").json()
    assert [p["id"] for p in detail["productions"]] == [production["id"]]
    assert detail["storyboards"][0]["id"] == storyboard["id"] and detail["scripts"]


def test_sdxl_productions_draw_eight_scenes_per_job(flow) -> None:  # type: ignore[no-untyped-def]
    for provider in ("local-cpu", "kaggle-free"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    scenes = [{"narration": f"Scene {i} words.", "visual": f"picture {i}"} for i in range(1, 11)]
    made = storyboarded_project(flow, scenes)
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json={"images": "sdxl"}
    ).json()
    jobs = [flow.get_job(job_id) for job_id in production["image_job_ids"]]
    assert [j["title"] for j in jobs] == ["Scenes 1-8", "Scenes 9-10"]
    assert jobs[1]["parameters"]["scenes"] == ["picture 9", "picture 10"]
    assert jobs[0]["parameters"]["style"] == "watercolour"
    assert jobs[0]["workflow_id"] == "image.sdxl-scenes@3"


def test_productions_only_follow_current_approved_drafts(flow) -> None:  # type: ignore[no-untyped-def]
    made = storyboarded_project(flow)
    project, storyboard = made["project"], made["storyboard"]
    pid = project["id"]

    # A newer approved script makes the storyboard stale.
    approved_script(flow, pid, SCRIPT + " Wow.")
    stale = flow.agent.post(f"/api/storyboards/{storyboard['id']}/produce", json={})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_storyboard"

    # A storyboard waiting for review cannot be produced.
    scenes = [*SCENES[:2], {**SCENES[2], "narration": SCENES[2]["narration"] + " Wow."}]
    pending = flow.agent.post(f"/api/projects/{pid}/storyboards", json={"scenes": scenes}).json()
    refused = flow.agent.post(f"/api/storyboards/{pending['id']}/produce", json={})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "storyboard_not_approved"

    # Music must be an approved music file of the project.
    flow.approve(pending["approval_id"])
    bad_music = flow.agent.post(
        f"/api/storyboards/{pending['id']}/produce", json={"music_asset_id": "ast_nope"}
    )
    assert bad_music.status_code == 422 and bad_music.json()["detail"]["code"] == "invalid_music"

    # The channel profile chooses the image source when the request does not.
    channel = project["channel_id"]
    flow.operator.patch(f"/api/channels/{channel}", json={"profile": {"image_source": "pixels"}})
    broken = flow.agent.post(f"/api/storyboards/{pending['id']}/produce", json={})
    assert broken.status_code == 422 and broken.json()["detail"]["code"] == "invalid_profile"
