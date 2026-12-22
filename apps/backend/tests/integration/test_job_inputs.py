"""Job inputs: a render job takes approved files from earlier jobs of the same project."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any

import pytest

from accc.database.models import Asset
from accc_worker.protocol import JobManifest

RENDER = "editing.vertical-short"


def approved_files(flow, workflow: str, project_id: str) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    """Run a mock job to the end and accept its results. Returns its files by role."""
    job = flow.job(workflow, project_id=project_id)
    flow.approve(job["approval_id"])
    manifest = flow.claim()
    assert manifest["job_id"] == job["id"]
    ack = flow.run_job(manifest)
    flow.approve(ack["approval_id"])
    files = flow.agent.get("/api/assets", params={"job_id": job["id"]}).json()
    assert {f["status"] for f in files} == {"approved"}
    return {f["role"]: f for f in files}


@pytest.fixture
def scene(flow):  # type: ignore[no-untyped-def]
    project = flow.default_project()
    image = approved_files(flow, "mock.placeholder-image", project)["image"]
    voice = approved_files(flow, "mock.narration", project)
    switched = flow.operator.patch("/api/providers/local-cpu", json={"enabled": True})
    assert switched.status_code == 200, switched.text
    return SimpleNamespace(
        project=project, image=image, narration=voice["narration"], captions=voice["captions"]
    )


def inputs_for(scene) -> list[dict[str, str]]:  # type: ignore[no-untyped-def]
    return [
        {"role": "images", "asset_id": scene.image["id"]},
        {"role": "narration", "asset_id": scene.narration["id"]},
        {"role": "captions", "asset_id": scene.captions["id"]},
    ]


def problems_of(response: Any) -> list[str]:
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_inputs", detail
    return detail["problems"]  # type: ignore[no-any-return]


def test_a_render_job_takes_approved_files(flow, scene) -> None:  # type: ignore[no-untyped-def]
    job = flow.job(RENDER, parameters={}, inputs=inputs_for(scene))
    assert job["status"] == "awaiting_approval", job
    assert job["inputs"] == inputs_for(scene)
    approval = flow.operator.get(f"/api/approvals/{job['approval_id']}").json()
    shown = {(i["role"], i["filename"]) for i in approval["details"]["inputs"]}
    assert shown == {
        ("images", "scene.png"),
        ("narration", "narration.wav"),
        ("captions", "captions.srt"),
    }


def test_inputs_are_checked(flow, scene) -> None:  # type: ignore[no-untyped-def]
    image = {"role": "images", "asset_id": scene.image["id"]}
    narration = {"role": "narration", "asset_id": scene.narration["id"]}

    def create(inputs: list[dict[str, str]], workflow: str = RENDER, **kw: Any) -> Any:
        params = {} if workflow == RENDER else None
        return flow.create_job(workflow, parameters=params, inputs=inputs, **kw)

    unknown = problems_of(
        create([image, narration, {"role": "sfx", "asset_id": scene.image["id"]}])
    )
    assert any(
        p.startswith("sfx:") and "allowed: images, clips, narration, captions, timings, music" in p
        for p in unknown
    )
    assert any("images: needs 1-30 file(s), got 0" in p for p in problems_of(create([narration])))
    assert any("narration: needs 1 file(s), got 0" in p for p in problems_of(create([image])))
    wrong_type = problems_of(
        create([{"role": "images", "asset_id": scene.narration["id"]}, narration])
    )
    assert any("is audio/wav; allowed: image/png" in p for p in wrong_type)
    assert any("listed twice" in p for p in problems_of(create([image, image, narration])))
    missing = problems_of(create([image, {"role": "narration", "asset_id": "ast_nope"}]))
    assert any("'ast_nope' not found" in p for p in missing)
    assert any("allowed: none" in p for p in problems_of(create([image], "mock.placeholder-image")))

    # A file still waiting for review cannot be used.
    pending = flow.job("mock.placeholder-image", project_id=scene.project)
    flow.approve(pending["approval_id"])
    flow.run_job(flow.claim())
    unreviewed = flow.agent.get("/api/assets", params={"job_id": pending["id"]}).json()[0]
    blocked = problems_of(create([{"role": "images", "asset_id": unreviewed["id"]}, narration]))
    assert any("is pending_review; only approved files can be used" in p for p in blocked)

    # Files belong to their project.
    other = flow.project()["id"]
    elsewhere = flow.create_job(RENDER, parameters={}, project_id=other, inputs=[image, narration])
    assert any("belongs to another project" in p for p in problems_of(elsewhere))


def test_the_worker_downloads_inputs_with_its_lease(flow, scene, agent) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job(RENDER, parameters={}, inputs=inputs_for(scene))
    response = flow.claim_response(providers=["local-cpu"], engines=["ffmpeg"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["job_id"] == job["id"]
    assert [(i["role"], i["asset_id"]) for i in manifest["inputs"]] == [
        (i["role"], i["asset_id"]) for i in inputs_for(scene)
    ]
    parsed = JobManifest.from_dict(manifest)  # the worker runtime reads the same format
    assert parsed.inputs[0].sha256 == scene.image["sha256"]

    url = f"/api/worker/jobs/{job['id']}/inputs/{scene.image['id']}"
    download = flow.worker.get(url, headers=flow.lease(manifest))
    assert download.status_code == 200, download.text
    assert hashlib.sha256(download.content).hexdigest() == scene.image["sha256"]
    assert download.headers["x-accc-sha256"] == scene.image["sha256"]
    assert flow.worker.get(url, headers={"X-ACCC-Lease": "stale"}).status_code == 409
    other = flow.worker.get(
        f"/api/worker/jobs/{job['id']}/inputs/ast_not_an_input", headers=flow.lease(manifest)
    )
    assert other.status_code == 404
    assert agent.get(url, headers=flow.lease(manifest)).status_code == 403


def test_input_licences_follow_the_files(flow, scene) -> None:  # type: ignore[no-untyped-def]
    # Pretend the image was made by a model whose licence forbids commercial use.
    with flow.runtime.db.write() as session:
        asset = session.get(Asset, scene.image["id"])
        assert asset is not None
        asset.meta = {
            **asset.meta,
            "provenance": {**asset.meta["provenance"], "model_id": "flux2-klein-9b"},
        }

    allowed = flow.job(RENDER, parameters={}, inputs=inputs_for(scene))
    assert allowed["status"] == "awaiting_approval"
    assert [w["code"] for w in allowed["policy_warnings"]] == ["input_model_non_commercial"]

    channel_id = flow.agent.get(f"/api/projects/{scene.project}").json()["channel_id"]
    monetised = flow.operator.patch(f"/api/channels/{channel_id}", json={"monetised": True})
    assert monetised.status_code == 200, monetised.text
    blocked = flow.job(RENDER, parameters={}, inputs=inputs_for(scene))
    assert blocked["status"] == "blocked_by_policy"
    codes = [r["code"] for r in blocked["policy_reasons"]]
    assert codes == ["input_model_non_commercial_on_monetised"]
    assert (
        "an input file was made with model 'flux2-klein-9b'"
        in blocked["policy_reasons"][0]["message"]
    )
