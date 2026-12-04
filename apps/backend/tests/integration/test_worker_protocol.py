"""Worker protocol accc.job/1 through the real HTTP API, with the real mock handlers."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from accc.api.app import run_maintenance

PNG_HEADERS = {"role": "image", "media_type": "image/png"}


def detail(response: Any) -> dict[str, Any]:
    return response.json()["detail"]  # type: ignore[no-any-return]


# -- the whole path ---------------------------------------------------------------------------


def test_full_image_job(flow, settings) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    manifest = flow.claim()
    assert manifest["protocol"] == "accc.job/1"
    assert manifest["job_id"] == job["id"]
    assert manifest["attempt"] == 1
    assert manifest["workflow"]["id"] == "mock.placeholder-image@1"
    assert manifest["parameters"]["prompt"] == "a fox in the snow"
    assert manifest["outputs"] == [
        {"role": "image", "media_types": ["image/png"], "min_count": 1, "max_count": 1}
    ]
    assert len(manifest["lease"]["token"]) >= 40

    ack = flow.run_job(manifest)
    assert ack["status"] == "completed"
    assert ack["duplicate"] is False
    assert len(ack["assets"]) == 1

    done = flow.get_job(job["id"])
    assert done["status"] == "completed"
    assert done["progress"] == 1.0
    assert done["attempt"] == 1
    assert done["log_tail"] == "done"
    assert [(e["from_status"], e["to_status"]) for e in done["events"]] == [
        (None, "draft"),
        ("draft", "awaiting_approval"),
        ("awaiting_approval", "queued"),
        ("queued", "claimed"),
        ("claimed", "running"),
        ("running", "uploading_result"),
        ("uploading_result", "completed"),
    ]

    asset = done["assets"][0]
    assert asset["status"] == "pending_review"
    assert asset["kind"] == "image"
    assert asset["metadata"]["width"] == 64
    assert asset["metadata"]["provenance"]["workflow_id"] == "mock.placeholder-image@1"
    assert asset["metadata"]["provenance"]["worker_id"] == "test-worker"

    content = flow.agent.get(asset["content_url"])
    assert content.status_code == 200
    assert content.headers["content-type"] == "image/png"
    assert content.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert hashlib.sha256(content.content).hexdigest() == asset["sha256"]

    stored = list(settings.media_path.rglob("*.png"))
    assert len(stored) == 1
    assert not any(settings.staging_path.iterdir())

    # The result waits for the operator; approving it approves the asset.
    review = flow.operator.get(f"/api/approvals/{ack['approval_id']}").json()
    assert review["action"] == "accept_result"
    assert review["status"] == "pending"
    flow.approve(ack["approval_id"])
    approved = flow.agent.get(f"/api/assets/{asset['id']}").json()
    assert approved["status"] == "approved"
    assert approved["decided_at"] is not None


def test_narration_job_returns_audio_and_captions(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job("mock.narration")
    manifest = flow.claim()
    ack = flow.run_job(manifest)
    assets = flow.agent.get("/api/assets", params={"job_id": manifest["job_id"]}).json()
    assert {a["role"]: a["media_type"] for a in assets} == {
        "narration": "audio/wav",
        "captions": "application/x-subrip",
    }
    flow.decide(ack["approval_id"], "reject", "voice is too robotic")
    statuses = {
        a["status"]
        for a in flow.agent.get("/api/assets", params={"job_id": manifest["job_id"]}).json()
    }
    assert statuses == {"rejected"}


def test_manifest_matches_the_worker_runtime(flow) -> None:  # type: ignore[no-untyped-def]
    """Contract test: what the server sends is exactly what accc_worker parses."""
    from accc_worker.protocol import JobManifest

    flow.queued_job("mock.narration")
    manifest = flow.claim()
    parsed = JobManifest.from_dict(manifest)
    assert parsed.job_id == manifest["job_id"]
    assert parsed.lease.token == manifest["lease"]["token"]
    assert [rule.role for rule in parsed.outputs] == ["narration", "captions"]
    assert parsed.limits.max_output_bytes == manifest["limits"]["max_output_bytes"]


# -- claiming ---------------------------------------------------------------------------------


def test_claim_with_nothing_waiting(flow) -> None:  # type: ignore[no-untyped-def]
    assert flow.claim() is None
    flow.job()  # awaiting approval: not claimable
    assert flow.claim() is None


def test_claim_matches_providers_and_engines(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    assert flow.claim(providers=["local-cpu"]) is None
    response = flow.claim_response(engines=["comfyui"])
    assert response.status_code == 204
    assert flow.claim() is not None


def test_each_job_goes_to_one_worker(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    assert flow.claim("worker-a") is not None
    assert flow.claim("worker-b") is None


def test_higher_priority_first(flow) -> None:  # type: ignore[no-untyped-def]
    low = flow.queued_job(priority=-1)
    high = flow.queued_job(priority=5)
    normal = flow.queued_job()
    order = [flow.claim(f"w{i}")["job_id"] for i in range(3)]
    assert order == [high["id"], normal["id"], low["id"]]


def test_claim_rules(flow) -> None:  # type: ignore[no-untyped-def]
    response = flow.claim_response(protocol="accc.job/2")
    assert response.status_code == 422
    assert detail(response)["code"] == "unsupported_protocol"
    assert flow.claim_response(worker_id="bad id!").status_code == 422
    response = flow.agent.post(
        "/api/worker/claim",
        json={
            "worker_id": "w",
            "providers": ["mock"],
            "engines": ["mock"],
            "protocol": "accc.job/1",
        },
    )
    assert response.status_code == 403
    assert detail(response)["code"] == "wrong_role"


def test_workers_are_listed(flow) -> None:  # type: ignore[no-untyped-def]
    flow.claim("acer-local")
    workers = flow.agent.get("/api/workers").json()
    assert [(w["id"], w["online"], w["providers"]) for w in workers] == [
        ("acer-local", True, ["mock"])
    ]


# -- leases -------------------------------------------------------------------------------------


def test_expired_lease_requeues_the_job(flow, clock, settings) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    first = flow.claim("worker-a")
    assert flow.heartbeat(first).status_code == 200
    clock.advance(settings.lease_seconds + 1)

    late = flow.heartbeat(first)
    assert late.status_code == 409
    assert detail(late)["code"] == "lease_conflict"

    second = flow.claim("worker-b")  # claiming also expires stale leases
    assert second["job_id"] == job["id"]
    assert second["attempt"] == 2
    assert ("running", "queued") in flow.events(job["id"])

    # The first worker's lease is dead: it can no longer upload or complete.
    outputs = flow.produce(first)
    stale_upload = flow.upload(first, outputs[0]["filename"], outputs[0]["content"], **PNG_HEADERS)
    assert stale_upload.status_code == 409
    assert flow.complete(first, flow.entries(outputs)).status_code == 409

    assert flow.run_job(second)["status"] == "completed"
    assert flow.get_job(job["id"])["attempt"] == 2


def test_heartbeats_keep_the_lease_alive(flow, clock, settings) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    manifest = flow.claim()
    for _ in range(3):
        clock.advance(settings.lease_seconds - 10)
        assert flow.heartbeat(manifest).status_code == 200
    assert flow.run_job(manifest)["status"] == "completed"


def test_lease_expiry_on_the_last_attempt_fails_the_job(  # type: ignore[no-untyped-def]
    flow, clock, settings
) -> None:
    job = flow.queued_job()
    for _ in range(settings.max_job_attempts):
        assert flow.claim() is not None
        clock.advance(settings.lease_seconds + 1)
    assert run_maintenance(flow.runtime) == 1
    failed = flow.get_job(job["id"])
    assert failed["status"] == "failed"
    assert failed["error_code"] == "lease_expired"
    assert flow.claim() is None


def test_maintenance_removes_upload_leftovers(flow, settings) -> None:  # type: ignore[no-untyped-def]
    leftover = settings.staging_path / "job_doesnotexist" / "1"
    leftover.mkdir(parents=True)
    (leftover / "half.png").write_bytes(b"x")
    run_maintenance(flow.runtime)
    assert not (settings.staging_path / "job_doesnotexist").exists()


def test_lease_header_is_required(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    manifest = flow.claim()
    path = f"/api/worker/jobs/{manifest['job_id']}/heartbeat"
    body = {"phase": "running", "progress": 0.1}
    assert flow.worker.post(path, json=body).status_code == 409
    wrong = {"X-ACCC-Lease": "not-the-lease"}
    assert flow.worker.post(path, json=body, headers=wrong).status_code == 409
    assert (
        flow.worker.post(
            "/api/worker/jobs/job_missing/heartbeat", json=body, headers=flow.lease(manifest)
        ).status_code
        == 404
    )


# -- completion -------------------------------------------------------------------------------


def test_repeated_completion_is_idempotent(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    manifest = flow.claim()
    outputs = flow.produce(manifest)
    flow.upload_all(manifest, outputs)
    first = flow.complete(manifest, flow.entries(outputs))
    second = flow.complete(manifest, flow.entries(outputs))
    assert first.status_code == second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["assets"] == first.json()["assets"]
    approvals = flow.operator.get("/api/approvals").json()
    assert len([a for a in approvals if a["action"] == "accept_result"]) == 1


def test_rejected_completion_changes_nothing(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job("mock.narration")
    manifest = flow.claim()
    assert flow.heartbeat(manifest).status_code == 200
    outputs = flow.produce(manifest)
    wav = next(o for o in outputs if o["role"] == "narration")
    srt = next(o for o in outputs if o["role"] == "captions")
    flow.upload_all(manifest, [wav])

    cases: list[tuple[list[dict[str, Any]], str]] = [
        ([wav], "output_count"),  # captions missing
        ([wav, srt], "missing_output"),  # captions listed but never uploaded
        ([wav, wav], "duplicate_output"),
        ([{**wav, "size": wav["size"] + 1}, srt], "size_mismatch"),
        ([{**wav, "sha256": "0" * 64}, srt], "checksum_mismatch"),
        ([{**wav, "role": "music"}, srt], "invalid_role"),
        ([{**wav, "media_type": "audio/mpeg"}, srt], "invalid_media_type"),
        ([{**wav, "filename": "CON.wav"}, srt], "invalid_filename"),
    ]
    for listed, code in cases:
        response = flow.complete(manifest, flow.entries(listed))
        assert response.status_code == 422, (code, response.text)
        assert detail(response)["code"] == code
        assert flow.get_job(manifest["job_id"])["status"] == "running"

    flow.upload_all(manifest, [srt])
    response = flow.complete(manifest, flow.entries([wav, srt]))
    assert response.status_code == 200, response.text


# -- uploads ------------------------------------------------------------------------------------


def test_upload_checks(flow) -> None:  # type: ignore[no-untyped-def]
    flow.queued_job()
    manifest = flow.claim()
    assert flow.heartbeat(manifest).status_code == 200
    png = flow.produce(manifest)[0]["content"]

    def upload(**changes: Any) -> Any:
        args: dict[str, Any] = {
            "filename": "image.png",
            "content": png,
            "role": "image",
            "media_type": "image/png",
        }
        args.update(changes)
        return flow.upload(manifest, **args)

    cases: list[tuple[dict[str, Any], int, str]] = [
        ({"filename": "CON.png"}, 422, "invalid_filename"),
        ({"filename": "nul.png"}, 422, "invalid_filename"),
        ({"filename": ".hidden.png"}, 422, "invalid_filename"),
        ({"filename": "image.jpg"}, 422, "invalid_media_type"),
        ({"role": "video"}, 422, "invalid_role"),
        ({"media_type": "image/jpeg", "filename": "image.jpg"}, 422, "invalid_media_type"),
        ({"checksum": ""}, 422, "missing_checksum"),
        ({"checksum": "a" * 64}, 422, "checksum_mismatch"),
        ({"content": b"<script>alert(1)</script>"}, 422, "invalid_content"),
        ({"headers": {"X-ACCC-Lease": "stolen"}}, 409, "lease_conflict"),
    ]
    for changes, status, code in cases:
        response = upload(**changes)
        assert response.status_code == status, (changes, response.text)
        assert detail(response)["code"] == code, changes
    assert flow.get_job(manifest["job_id"])["status"] == "running"
    assert upload().status_code == 201


def test_upload_size_limit(  # type: ignore[no-untyped-def]
    start_app, make_flow: Callable[[TestClient], Any]
) -> None:
    flow = make_flow(start_app(max_upload_bytes=2048))
    flow.queued_job("mock.narration")
    manifest = flow.claim()
    wav = next(o for o in flow.produce(manifest) if o["role"] == "narration")
    assert wav["size"] > 2048  # uncompressed audio
    response = flow.upload(manifest, wav["filename"], wav["content"], "narration", "audio/wav")
    assert response.status_code == 413
    assert detail(response)["code"] == "payload_too_large"
    assert flow.get_job(manifest["job_id"])["status"] == "claimed"


# -- failures, retries and cancellation ------------------------------------------------------------


def test_retryable_failure_is_retried_until_the_limit(flow, settings) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    for attempt in range(1, settings.max_job_attempts + 1):
        manifest = flow.claim()
        assert manifest["attempt"] == attempt
        ack = flow.fail(manifest, retryable=True)
        assert ack.status_code == 200
    failed = flow.get_job(job["id"])
    assert failed["status"] == "failed"
    assert failed["error_code"] == "transient_error"
    assert failed["attempt"] == settings.max_job_attempts
    assert flow.events(job["id"]).count(("failed", "queued")) == settings.max_job_attempts - 1
    assert flow.claim() is None


def test_fatal_failure_then_manual_retry(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    manifest = flow.claim()
    assert flow.fail(manifest, code="bad_prompt", retryable=False).json()["status"] == "failed"
    assert flow.agent.post(f"/api/jobs/{job['id']}/retry").json()["status"] == "queued"
    again = flow.claim()
    assert again["attempt"] == 2
    assert flow.run_job(again)["status"] == "completed"
    response = flow.agent.post(f"/api/jobs/{job['id']}/retry")
    assert response.status_code == 409


def test_retry_after_the_last_attempt_grants_one_more(flow, settings) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    for _ in range(settings.max_job_attempts):
        flow.fail(flow.claim(), retryable=True)
    retried = flow.agent.post(f"/api/jobs/{job['id']}/retry").json()
    assert retried["status"] == "queued"
    assert retried["max_attempts"] == settings.max_job_attempts + 1


def test_cancel_while_running(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.queued_job()
    manifest = flow.claim()
    assert flow.heartbeat(manifest).json()["cancel_requested"] is False
    cancelled = flow.agent.post(f"/api/jobs/{job['id']}/cancel", json={"reason": "wrong prompt"})
    assert cancelled.json()["status"] == "cancelled"

    beat = flow.heartbeat(manifest)
    assert beat.status_code == 200
    assert beat.json()["cancel_requested"] is True
    outputs = flow.produce(manifest)
    upload = flow.upload(manifest, outputs[0]["filename"], outputs[0]["content"], **PNG_HEADERS)
    assert upload.status_code == 409
    assert flow.complete(manifest, flow.entries(outputs)).status_code == 409
    assert flow.fail(manifest).status_code == 409
    final = flow.get_job(job["id"])
    assert final["status"] == "cancelled"
    assert final["cancel_reason"] == "wrong prompt"
    assert flow.agent.post(f"/api/jobs/{job['id']}/cancel").status_code == 409
