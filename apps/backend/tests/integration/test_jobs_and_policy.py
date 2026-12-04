"""Creating jobs: parameters, generation approval, and the spend and licence policy.

The policy is checked three times: when a job is created, when the operator
approves it and when a worker claims it, because facts can change in between.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def reason_codes(job: dict[str, Any]) -> list[str]:
    return [r["code"] for r in job["policy_reasons"]]


# -- creating and approving -------------------------------------------------------------------


def test_new_jobs_wait_for_the_operator(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.job(title="Fox scene")
    assert job["status"] == "awaiting_approval"
    assert job["title"] == "Fox scene"
    assert job["requested_by"] == "agent"
    assert job["policy_reasons"] == []
    assert job["parameters"]["seed"] is None  # defaults filled in
    approval = flow.operator.get(f"/api/approvals/{job['approval_id']}").json()
    assert approval["action"] == "run_generation"
    assert approval["status"] == "pending"
    assert approval["details"]["provider_cost_class"] == "free"
    assert approval["details"]["parameters"] == job["parameters"]
    assert flow.claim() is None

    flow.approve(job["approval_id"])
    decided = flow.operator.get(f"/api/approvals/{job['approval_id']}").json()
    assert (decided["status"], decided["decided_by"]) == ("approved", "operator")
    assert flow.get_job(job["id"])["status"] == "queued"
    again = flow.decide(job["approval_id"])
    assert again.status_code == 409


def test_operator_can_reject_generation(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.job()
    response = flow.decide(job["approval_id"], "reject", "not on brand")
    assert response.json()["status"] == "rejected"
    rejected = flow.get_job(job["id"])
    assert rejected["status"] == "cancelled"
    assert rejected["cancel_reason"] == "generation rejected: not on brand"


def test_generation_approval_can_be_switched_off(  # type: ignore[no-untyped-def]
    home: Path, start_app, make_flow
) -> None:
    (home / "config" / "approval-policy.toml").write_text(
        "[run_generation]\nrequired = false\n", encoding="utf-8"
    )
    flow = make_flow(start_app())
    job = flow.job()
    assert job["status"] == "queued"
    assert job["approval_id"] is None
    assert "switched off" in flow.get_job(job["id"])["events"][-1]["message"]


def test_parameters_are_validated(flow) -> None:  # type: ignore[no-untyped-def]
    response = flow.create_job(parameters={"width": 10, "colour": "red"})
    assert response.status_code == 422
    body = response.json()["detail"]
    assert body["code"] == "invalid_parameters"
    problems = " ".join(body["problems"])
    assert "'prompt' is a required property" in problems
    assert "width" in problems
    assert "colour" in problems


def test_workflow_and_provider_must_exist_and_match(flow) -> None:  # type: ignore[no-untyped-def]
    assert flow.create_job("no.such-workflow").status_code == 404
    assert flow.create_job("mock.placeholder-image@9").status_code == 404
    wrong = flow.create_job(provider_id="local-cpu")
    assert wrong.status_code == 422
    assert "cannot run on provider" in wrong.json()["detail"]["message"]
    exact = flow.job("mock.placeholder-image@1")
    assert exact["workflow_id"] == "mock.placeholder-image@1"


def test_archived_projects_and_channels_take_no_new_work(flow) -> None:  # type: ignore[no-untyped-def]
    project = flow.project()
    flow.agent.patch(f"/api/projects/{project['id']}", json={"archived": True})
    response = flow.create_job(project_id=project["id"])
    assert response.status_code == 422
    assert "archived" in response.json()["detail"]["message"]

    channel = flow.channel()
    flow.operator.patch(f"/api/channels/{channel['id']}", json={"archived": True})
    response = flow.agent.post("/api/projects", json={"channel_id": channel["id"], "title": "x"})
    assert response.status_code == 422


def test_cancelling_a_waiting_job_withdraws_its_approval(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.job()
    flow.agent.post(f"/api/jobs/{job['id']}/cancel", json={"reason": "duplicate"})
    approval = flow.operator.get(f"/api/approvals/{job['approval_id']}").json()
    assert approval["status"] == "cancelled"
    assert flow.decide(job["approval_id"]).status_code == 409


def test_listing_and_filtering_jobs(flow) -> None:  # type: ignore[no-untyped-def]
    waiting = flow.job()
    queued = flow.queued_job()
    other_project = flow.project()
    elsewhere = flow.job(project_id=other_project["id"])

    def ids(**params: Any) -> set[str]:
        return {j["id"] for j in flow.agent.get("/api/jobs", params=params).json()}

    assert ids(status="queued") == {queued["id"]}
    assert ids(status=["queued", "awaiting_approval"]) == {
        waiting["id"],
        queued["id"],
        elsewhere["id"],
    }
    assert ids(project_id=other_project["id"]) == {elsewhere["id"]}
    assert flow.agent.get("/api/jobs", params={"status": "bogus"}).status_code == 422


# -- spend policy ------------------------------------------------------------------------------


def test_paid_provider_is_refused(policy_flow) -> None:  # type: ignore[no-untyped-def]
    job = policy_flow.job("test.any-provider", provider_id="comfy-partner-nodes")
    assert job["status"] == "blocked_by_policy"
    assert reason_codes(job) == ["provider_paid", "provider_excluded", "provider_disabled"]
    assert job["approval_id"] is None
    assert policy_flow.operator.get("/api/approvals").json() == []
    actions = [
        e["action"]
        for e in policy_flow.operator.get("/api/audit", params={"subject_id": job["id"]}).json()
    ]
    assert "job.blocked_by_policy" in actions


def test_planned_provider_is_refused(policy_flow) -> None:  # type: ignore[no-untyped-def]
    job = policy_flow.job("test.any-provider", provider_id="kaggle-free")
    assert reason_codes(job) == ["provider_not_integrated", "provider_disabled"]


def test_providers_start_switched_off(policy_flow) -> None:  # type: ignore[no-untyped-def]
    assert reason_codes(policy_flow.job("test.any-provider", provider_id="test-remote")) == [
        "provider_disabled"
    ]
    assert reason_codes(policy_flow.job("test.any-provider", provider_id="test-trial")) == [
        "provider_trial_not_approved"
    ]


def test_stale_verification_is_refused(policy_flow, clock) -> None:  # type: ignore[no-untyped-def]
    enabled = policy_flow.operator.patch("/api/providers/test-remote", json={"enabled": True})
    assert enabled.json()["provider"]["enabled"] is True
    assert policy_flow.job("test.any-provider", provider_id="test-remote")["status"] == (
        "awaiting_approval"
    )
    clock.advance(200 * 86400)
    job = policy_flow.job("test.any-provider", provider_id="test-remote")
    assert reason_codes(job) == ["provider_verification_stale"]


# -- licence policy -----------------------------------------------------------------------------


def test_non_commercial_model(policy_flow) -> None:  # type: ignore[no-untyped-def]
    monetised = policy_flow.project(policy_flow.channel(monetised=True)["id"])
    plain = policy_flow.project(policy_flow.channel(monetised=False)["id"])
    refused = policy_flow.job("test.non-commercial", project_id=monetised["id"])
    assert reason_codes(refused) == ["model_non_commercial_on_monetised"]
    warned = policy_flow.job("test.non-commercial", project_id=plain["id"])
    assert warned["status"] == "awaiting_approval"
    assert [w["code"] for w in warned["policy_warnings"]] == ["model_non_commercial"]
    approval = policy_flow.operator.get(f"/api/approvals/{warned['approval_id']}").json()
    assert approval["details"]["warnings"] == warned["policy_warnings"]


def test_unreviewed_licence_is_refused_everywhere(policy_flow) -> None:  # type: ignore[no-untyped-def]
    job = policy_flow.job("test.unreviewed")
    assert reason_codes(job) == ["model_licence_unknown"]


# -- facts change after the request ---------------------------------------------------------------


def test_policy_is_checked_again_at_approval(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.job()
    flow.operator.patch("/api/providers/mock", json={"enabled": False, "note": "maintenance"})
    flow.approve(job["approval_id"])
    blocked = flow.get_job(job["id"])
    assert blocked["status"] == "blocked_by_policy"
    assert reason_codes(blocked) == ["provider_disabled"]
    assert blocked["events"][-1]["message"] == "refused by policy at approval"


def test_policy_is_checked_again_at_claim(policy_flow) -> None:  # type: ignore[no-untyped-def]
    channel = policy_flow.channel(monetised=False)
    project = policy_flow.project(channel["id"])
    job = policy_flow.queued_job("test.non-commercial", project_id=project["id"])
    policy_flow.operator.patch(f"/api/channels/{channel['id']}", json={"monetised": True})
    assert policy_flow.claim() is None
    blocked = policy_flow.get_job(job["id"])
    assert blocked["status"] == "blocked_by_policy"
    assert reason_codes(blocked) == ["model_non_commercial_on_monetised"]


def test_stale_provider_parks_queued_jobs(policy_flow, clock) -> None:  # type: ignore[no-untyped-def]
    operator = policy_flow.operator
    operator.patch("/api/providers/test-remote", json={"enabled": True})
    job = policy_flow.queued_job("test.any-provider", provider_id="test-remote")
    clock.advance(200 * 86400)
    assert policy_flow.claim(providers=["test-remote"]) is None
    parked = policy_flow.get_job(job["id"])
    assert parked["status"] == "waiting_for_provider"
    assert reason_codes(parked) == ["provider_verification_stale"]

    # Re-verified (here: time is back to normal) and switched on again: the job returns.
    clock.reset()
    operator.patch("/api/providers/test-remote", json={"enabled": False})
    operator.patch("/api/providers/test-remote", json={"enabled": True})
    resumed = policy_flow.get_job(job["id"])
    assert resumed["status"] == "queued"
    assert resumed["policy_reasons"] == []
    assert policy_flow.claim(providers=["test-remote"])["job_id"] == job["id"]
