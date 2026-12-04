"""AI Studio requests, research sources, script and storyboard versions (Milestone 4)."""

from __future__ import annotations

from typing import Any

from accc.domain.approvals import build_approval_policy

SCRIPT = (
    "A red fox hears a mouse under deep snow. It leaps high, nose first. "
    "Scientists think it uses the magnetic field to aim."
)
SCENES = [
    {"narration": "A red fox hears a mouse under deep snow.", "visual": "a red fox listening"},
    {"narration": "It leaps high, nose first.", "visual": "a fox mid-leap over snow"},
    {"narration": "Scientists think it uses the magnetic field to aim.", "visual": "a compass"},
]


def started_project(flow: Any) -> dict[str, Any]:
    channel = flow.channel()
    request = flow.operator.post(
        "/api/requests", json={"channel_id": channel["id"], "title": "Snow fox", "brief": "Why?"}
    ).json()
    response = flow.agent.post(f"/api/requests/{request['id']}/start")
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def write_script(flow: Any, project_id: str, body: str = SCRIPT, **fields: Any) -> dict[str, Any]:
    response = flow.agent.post(
        f"/api/projects/{project_id}/scripts", json={"title": "Snow fox", "body": body, **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def approved_script(flow: Any, project_id: str, body: str = SCRIPT) -> dict[str, Any]:
    script = write_script(flow, project_id, body)
    flow.approve(script["approval_id"])
    return flow.agent.get(f"/api/scripts/{script['id']}").json()  # type: ignore[no-any-return]


def test_requests_pitches_and_starting_a_project(flow) -> None:  # type: ignore[no-untyped-def]
    channel = flow.channel()
    ask = {"channel_id": channel["id"], "title": "Snow fox", "brief": "Why do foxes dive?"}
    request = flow.operator.post("/api/requests", json=ask).json()
    assert (request["kind"], request["status"]) == ("request", "open")
    pitch = flow.agent.post("/api/requests", json={**ask, "title": "Octopus colours"}).json()
    assert (pitch["kind"], pitch["status"]) == ("pitch", "proposed")

    # Only the operator accepts or declines.
    decision = {"decision": "accept", "note": "yes"}
    assert (
        flow.agent.post(f"/api/requests/{pitch['id']}/decision", json=decision).status_code == 403
    )
    accepted = flow.operator.post(f"/api/requests/{pitch['id']}/decision", json=decision).json()
    assert accepted["status"] == "open" and accepted["decided_by"] == "operator"
    again = flow.operator.post(f"/api/requests/{pitch['id']}/decision", json=decision)
    assert again.status_code == 409

    # A proposed pitch cannot be started; an open request can, once.
    other = flow.agent.post("/api/requests", json={**ask, "title": "Bees"}).json()
    assert flow.agent.post(f"/api/requests/{other['id']}/start").status_code == 409
    project = flow.agent.post(f"/api/requests/{request['id']}/start").json()
    assert project["title"] == "Snow fox" and project["brief"] == "Why do foxes dive?"
    started = flow.agent.get(f"/api/requests/{request['id']}").json()
    assert (started["status"], started["project_id"]) == ("in_progress", project["id"])
    assert flow.agent.post(f"/api/requests/{request['id']}/start").status_code == 409
    declined = flow.operator.post(
        f"/api/requests/{request['id']}/decision", json={"decision": "decline"}
    )
    assert declined.status_code == 409  # started requests stay

    listed = flow.agent.get("/api/requests", params={"status": "proposed"}).json()
    assert [r["id"] for r in listed] == [other["id"]]


def test_sources_and_script_versions(flow) -> None:  # type: ignore[no-untyped-def]
    project = started_project(flow)
    pid = project["id"]
    bad = flow.agent.post(
        f"/api/projects/{pid}/sources", json={"url": "ftp://example.com/x", "title": "X"}
    )
    assert bad.status_code == 422
    source = flow.agent.post(
        f"/api/projects/{pid}/sources",
        json={"url": "https://example.org/fox", "title": "Fox study", "publisher": "Example"},
    ).json()
    assert source["accessed_on"] and source["created_by"] == "agent"

    unknown = flow.agent.post(
        f"/api/projects/{pid}/scripts",
        json={"title": "T", "body": SCRIPT, "claims": [{"text": "x", "source_ids": ["src_no"]}]},
    )
    assert unknown.status_code == 422 and unknown.json()["detail"]["code"] == "unknown_sources"

    claims = [
        {"text": "Foxes aim with the magnetic field", "source_ids": [source["id"]]},
        {"text": "They hear mice under snow"},
    ]
    v1 = write_script(flow, pid, claims=claims)
    assert (v1["version"], v1["status"], v1["word_count"]) == (1, "pending_approval", 23)
    assert v1["estimated_seconds"] > 0
    assert [c["code"] for c in v1["checks"]] == ["very_short", "unsourced_claims"]
    approval = flow.operator.get(f"/api/approvals/{v1['approval_id']}").json()
    assert approval["action"] == "approve_script" and approval["subject_type"] == "script"
    assert approval["details"]["body"] == SCRIPT
    assert approval["details"]["claims"][0]["sources"][0]["url"] == "https://example.org/fox"
    assert flow.agent.get(f"/api/projects/{pid}").json()["status"] == "in_production"

    # A new version replaces the one still waiting; its approval is cancelled.
    v2 = write_script(flow, pid, SCRIPT + " Amazing.")
    assert v2["version"] == 2
    assert flow.agent.get(f"/api/scripts/{v1['id']}").json()["status"] == "superseded"
    cancelled = flow.operator.get(f"/api/approvals/{v1['approval_id']}").json()
    assert cancelled["status"] == "cancelled" and "script v2" in cancelled["decision_note"]
    assert flow.decide(v1["approval_id"]).status_code == 409

    # The agent cannot decide; the operator can reject with a note.
    agent_try = flow.agent.post(
        f"/api/approvals/{v2['approval_id']}/decision", json={"decision": "approve"}
    )
    assert agent_try.status_code == 403
    assert flow.decide(v2["approval_id"], "reject", "too long").status_code == 200
    assert flow.agent.get(f"/api/scripts/{v2['id']}").json()["status"] == "rejected"
    versions = flow.agent.get(f"/api/projects/{pid}/scripts").json()
    assert [s["version"] for s in versions] == [2, 1]


def test_scripts_are_compared_with_earlier_ones(flow) -> None:  # type: ignore[no-untyped-def]
    first = started_project(flow)
    write_script(flow, first["id"])
    second = flow.project(channel_id=first["channel_id"], title="Another")
    near = write_script(flow, second["id"], SCRIPT.replace("deep", "thick"))
    warning = [c for c in near["checks"] if c["code"] == "near_copy"]
    assert warning and warning[0]["project_id"] == first["id"] and warning[0]["score"] >= 0.5
    fresh = write_script(flow, second["id"], "Octopuses taste with their arms and blush.")
    assert not [c for c in fresh["checks"] if c["code"] in ("near_copy", "overlap")]


def test_storyboards_reuse_the_approved_script(flow) -> None:  # type: ignore[no-untyped-def]
    project = started_project(flow)
    pid = project["id"]
    board = {"style": "watercolour", "scenes": SCENES}
    early = flow.agent.post(f"/api/projects/{pid}/storyboards", json=board)
    assert early.status_code == 409 and early.json()["detail"]["code"] == "no_approved_script"

    script = approved_script(flow, pid)
    changed = [SCENES[0], {**SCENES[1], "narration": "It jumps high, nose first."}, SCENES[2]]
    wrong = flow.agent.post(f"/api/projects/{pid}/storyboards", json={"scenes": changed})
    assert wrong.status_code == 422
    detail = wrong.json()["detail"]
    assert detail["code"] == "scenes_do_not_match_script" and "'jumps'" in detail["problems"][0]

    stale = flow.agent.post(
        f"/api/projects/{pid}/storyboards", json={**board, "script_id": "scr_other"}
    )
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_script"

    response = flow.agent.post(f"/api/projects/{pid}/storyboards", json=board)
    assert response.status_code == 201, response.text
    storyboard = response.json()
    assert storyboard["script_id"] == script["id"] and storyboard["version"] == 1
    assert [s["words"] for s in storyboard["scenes"]] == [9, 5, 9]
    approval = flow.operator.get(f"/api/approvals/{storyboard['approval_id']}").json()
    assert approval["action"] == "approve_storyboard"
    assert approval["details"]["scenes"][1]["visual"] == "a fox mid-leap over snow"
    flow.approve(storyboard["approval_id"])
    assert flow.agent.get(f"/api/storyboards/{storyboard['id']}").json()["status"] == "approved"


def test_reviews_can_be_switched_off(flow) -> None:  # type: ignore[no-untyped-def]
    flow.runtime.approval_policy = build_approval_policy(
        {"approve_script": False, "approve_storyboard": False}
    )
    project = started_project(flow)
    script = write_script(flow, project["id"])
    assert script["status"] == "approved" and script["approval_id"] is None
    board = flow.agent.post(
        f"/api/projects/{project['id']}/storyboards", json={"scenes": SCENES}
    ).json()
    assert board["status"] == "approved"
    events = flow.operator.get("/api/audit", params={"subject_id": script["id"]}).json()
    assert any("switched off" in str(e["details"]) for e in events)
