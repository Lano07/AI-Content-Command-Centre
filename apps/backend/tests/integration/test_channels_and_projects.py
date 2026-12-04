"""Channels (operator) and projects (operator or agent)."""

from __future__ import annotations

from typing import Any


def test_create_and_read_a_channel(operator, agent) -> None:  # type: ignore[no-untyped-def]
    response = operator.post(
        "/api/channels",
        json={
            "name": "Bedtime Stories",
            "kind": "kids",
            "audience": "made_for_kids",
            "monetised": True,
            "language": "en-GB",
            "profile": {"tone": "calm"},
        },
    )
    assert response.status_code == 201, response.text
    channel = response.json()
    assert channel["slug"] == "bedtime-stories"
    assert channel["id"].startswith("chn_")
    assert agent.get(f"/api/channels/{channel['id']}").json()["profile"] == {"tone": "calm"}
    assert [c["id"] for c in agent.get("/api/channels").json()] == [channel["id"]]


def test_channel_rules(operator) -> None:  # type: ignore[no-untyped-def]
    assert operator.post("/api/channels", json={"name": "Clips"}).status_code == 201
    duplicate = operator.post("/api/channels", json={"name": "clips!"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "duplicate_slug"
    for bad in (
        {"name": ""},
        {"name": "x", "slug": "Not A Slug"},
        {"name": "x", "language": "english"},
        {"name": "x", "kind": "news"},
    ):
        assert operator.post("/api/channels", json=bad).status_code == 422, bad
    assert operator.get("/api/channels/chn_missing").status_code == 404


def test_update_and_archive_a_channel(operator) -> None:  # type: ignore[no-untyped-def]
    channel = operator.post("/api/channels", json={"name": "Entertainment"}).json()
    path = f"/api/channels/{channel['id']}"
    updated = operator.patch(path, json={"monetised": True, "description": "Weekly shorts"})
    assert updated.json()["monetised"] is True
    assert operator.patch(path, json={"name": None}).status_code == 422
    archived = operator.patch(path, json={"archived": True}).json()
    assert archived["archived_at"] is not None
    assert operator.get("/api/channels").json() == []
    assert len(operator.get("/api/channels", params={"include_archived": True}).json()) == 1
    events = operator.get("/api/audit", params={"subject_id": channel["id"]}).json()
    update = next(
        e for e in events if e["action"] == "channel.updated" and "monetised" in e["details"]
    )
    assert update["details"]["monetised"] == {"from": False, "to": True}


def test_projects(flow) -> None:  # type: ignore[no-untyped-def]
    channel = flow.channel(name="Kids Corner", kind="kids")
    project = flow.project(
        channel["id"], title="Counting sheep", format="episode", brief="A calm counting song"
    )
    assert project["status"] == "draft"
    assert project["created_by"] == "agent"
    path = f"/api/projects/{project['id']}"
    changed = flow.agent.patch(path, json={"status": "in_production"}).json()
    assert changed["status"] == "in_production"
    flow.job(project_id=project["id"])
    detail: dict[str, Any] = flow.agent.get(path).json()
    assert detail["channel"]["name"] == "Kids Corner"
    assert len(detail["jobs"]) == 1
    assert len(detail["approvals"]) == 1
    assert detail["assets"] == []
    listed = flow.agent.get("/api/projects", params={"channel_id": channel["id"]}).json()
    assert [p["id"] for p in listed] == [project["id"]]
    missing = flow.agent.post("/api/projects", json={"channel_id": "chn_x", "title": "x"})
    assert missing.status_code == 404
