"""The editorial checklist guards the approval of a finished video (ADR-028)."""

from __future__ import annotations

import json
from typing import Any

from tests.conftest import sha256
from tests.integration.test_library import add_track
from tests.integration.test_pipeline_production import (
    approve_pending,
    run_fake_narration,
    storyboarded_project,
)

MP4 = b"\x00\x00\x00\x18ftypmp42" + bytes(64)


def run_fake_render(flow: Any) -> None:
    response = flow.claim_response("cpu-worker", ["local-cpu"], engines=["ffmpeg"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["workflow"]["key"] == "editing.vertical-short"
    report = json.dumps({"passed": True, "checks": []}).encode()
    files = [
        ("video.mp4", MP4, "video", "video/mp4", {"duration_seconds": 9.9}),
        ("report.json", report, "report", "application/json", {"passed": True, "checks": 9}),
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


def finished_video(flow: Any, music: bool = False) -> dict[str, Any]:
    """A production taken all the way to a video waiting for review."""
    for provider in ("local-cpu", "mock"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    made = storyboarded_project(flow)
    body: dict[str, Any] = {"images": "placeholder"}
    if music:
        made["track"] = add_track(flow)
        asset = flow.agent.post(
            f"/api/projects/{made['project']['id']}/music",
            json={"library_item_id": made["track"]["id"]},
        ).json()
        body["music_asset_id"] = asset["id"]
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce", json=body
    ).json()
    approve_pending(flow)
    run_fake_narration(flow, word_count=23)
    for _ in range(3):
        flow.run_job(flow.claim())
    approve_pending(flow)
    production = flow.agent.post(f"/api/productions/{production['id']}/render", json={}).json()
    approve_pending(flow)  # the render job
    run_fake_render(flow)
    production = flow.agent.get(f"/api/productions/{production['id']}").json()
    assert production["stage"] == "video_review", production
    job = flow.get_job(production["render_job_id"])
    assets = flow.agent.get("/api/assets", params={"job_id": job["id"]}).json()
    video = next(a for a in assets if a["role"] == "video")
    return {**made, "production": production, "job": job, "video": video}


def test_a_video_is_approved_only_after_its_checklist(flow) -> None:  # type: ignore[no-untyped-def]
    made = finished_video(flow)
    video, job = made["video"], made["job"]
    url = f"/api/assets/{video['id']}/editorial"

    state = flow.agent.get(url).json()
    automatic = {i["key"]: i["state"] for i in state["items"] if i["kind"] == "auto"}
    assert automatic == {
        "export_checks": "pass",
        "approved_drafts": "pass",
        "claims_sourced": "pass",
        "originality": "pass",
        "music_variety": "n/a",
        "licences": "pass",
    }
    manual = [i["key"] for i in state["items"] if i["kind"] == "manual"]
    assert manual == [
        "facts_checked",
        "original_value",
        "rights_cleared",
        "not_misleading",
        "audience_fit",
    ]
    assert not state["complete"] and len(state["missing"]) == 6

    review = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    assert [a["action"] for a in review] == ["accept_result"]
    refused = flow.decide(review[0]["id"])
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "checklist_incomplete"
    assert flow.agent.get(f"/api/assets/{video['id']}").json()["status"] == "pending_review"

    # The quality reviewer reports; only the operator ticks.
    assert flow.agent.put(url, json={"answers": {"facts_checked": True}}).status_code == 403
    report = {
        "summary": "Clear and accurate; scene 2 is a little dark.",
        "recommendation": "approve",
        "findings": [{"severity": "minor", "area": "pictures", "text": "Scene 2 is dark."}],
    }
    reported = flow.agent.post(f"{url}/report", json=report).json()
    assert reported["report"]["by"] == "agent" and reported["report"]["recommendation"] == "approve"
    unknown = flow.operator.put(url, json={"answers": {"vibes": True}})
    assert unknown.status_code == 422

    every = dict.fromkeys(manual, True)
    partly = flow.operator.put(url, json={"answers": every}).json()
    assert not partly["complete"] and partly["missing"] == [
        "Decide whether the video needs YouTube's altered or synthetic content label"
    ]
    done = flow.operator.put(url, json={"synthetic_media": False, "notes": "fine"}).json()
    assert done["complete"] and done["synthetic_media"] is False
    assert all(i["checked_by"] == "operator" for i in done["items"] if i["kind"] == "manual")

    assert flow.decide(review[0]["id"]).status_code == 200
    assert flow.agent.get(f"/api/assets/{video['id']}").json()["status"] == "approved"
    project = flow.agent.get(f"/api/projects/{made['project']['id']}").json()
    assert project["status"] == "approved"
    assert project["requests"][0]["status"] == "done"
    assert project["productions"][0]["stage"] == "done"
    closed = flow.operator.put(url, json={"answers": {"facts_checked": False}})
    assert closed.status_code == 409

    # Only videos have a checklist.
    report_asset = next(
        a
        for a in flow.agent.get("/api/assets", params={"job_id": job["id"]}).json()
        if a["role"] == "report"
    )
    not_video = flow.agent.get(f"/api/assets/{report_asset['id']}/editorial")
    assert not_video.status_code == 422


def test_a_rejected_video_sends_the_project_back(flow) -> None:  # type: ignore[no-untyped-def]
    made = finished_video(flow)
    review = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    assert flow.decide(review[0]["id"], "reject", "music too loud").status_code == 200
    project = flow.agent.get(f"/api/projects/{made['project']['id']}").json()
    assert project["status"] == "changes_requested"
    production = project["productions"][0]
    assert production["stage"] == "video_rejected"
    # A rejected video may be rendered again.
    again = flow.agent.post(f"/api/productions/{production['id']}/render", json={})
    assert again.status_code == 200, again.text
    assert again.json()["render_job_id"] != production["render_job_id"]


def test_the_checklist_warns_about_reused_music(flow) -> None:  # type: ignore[no-untyped-def]
    made = finished_video(flow, music=True)
    url = f"/api/assets/{made['video']['id']}/editorial"

    def variety() -> dict[str, Any]:
        items = flow.agent.get(url).json()["items"]
        return next(i for i in items if i["key"] == "music_variety")  # type: ignore[no-any-return]

    assert variety()["state"] == "pass"
    credit = next(i for i in flow.agent.get(url).json()["items"] if i["key"] == "licences")
    assert "Calm piano by Example" in credit["detail"]  # the credit line to publish
    for number in range(3):
        other = flow.project(channel_id=made["project"]["channel_id"], title=f"Other {number}")
        flow.agent.post(
            f"/api/projects/{other['id']}/music", json={"library_item_id": made["track"]["id"]}
        )
    warned = variety()
    assert warned["state"] == "warn" and "3 other projects" in warned["detail"]
