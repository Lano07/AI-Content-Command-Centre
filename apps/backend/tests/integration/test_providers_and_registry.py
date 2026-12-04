"""Provider switches (operator only) and synchronising the registry files at start-up."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from accc.registry import RegistryError


def providers_by_id(client: Any) -> dict[str, dict[str, Any]]:
    return {p["id"]: p for p in client.get("/api/providers").json()}


def audit_actions(client: Any, subject_id: str) -> list[str]:
    events = client.get("/api/audit", params={"subject_id": subject_id}).json()
    return [e["action"] for e in reversed(events)]


# -- provider switches ----------------------------------------------------------------------------


def test_providers_show_what_the_policy_allows(operator) -> None:  # type: ignore[no-untyped-def]
    providers = providers_by_id(operator)
    mock = providers["mock"]
    assert mock["enabled"] is True
    assert mock["policy"] == {"can_enable": True, "needs_approval": False, "reasons": []}
    claude = providers["claude-api"]
    assert claude["enabled"] is False
    assert claude["policy"]["can_enable"] is False
    assert [r["code"] for r in claude["policy"]["reasons"]] == [
        "provider_paid",
        "provider_excluded",
    ]
    colab = providers["colab-free"]
    assert [r["code"] for r in colab["policy"]["reasons"]] == ["provider_not_integrated"]
    kaggle = providers["kaggle-free"]  # integrated in Milestone 3: off until the operator says
    assert kaggle["enabled"] is False
    assert kaggle["policy"] == {"can_enable": True, "needs_approval": False, "reasons": []}
    assert [p for p in providers.values() if p["enabled"]] == [mock]


def test_paid_providers_can_never_be_enabled(operator) -> None:  # type: ignore[no-untyped-def]
    response = operator.patch("/api/providers/claude-api", json={"enabled": True})
    assert response.status_code == 422
    body = response.json()["detail"]
    assert body["code"] == "policy_denied"
    assert [r["code"] for r in body["reasons"]] == ["provider_paid", "provider_excluded"]
    assert providers_by_id(operator)["claude-api"]["enabled"] is False
    assert "provider.enabled" not in audit_actions(operator, "claude-api")


def test_operator_switches_a_free_provider(flow) -> None:  # type: ignore[no-untyped-def]
    operator = flow.operator
    off = operator.patch("/api/providers/mock", json={"enabled": False, "note": "pause"})
    assert off.json()["provider"]["enabled"] is False
    assert flow.job()["status"] == "blocked_by_policy"
    on = operator.patch("/api/providers/mock", json={"enabled": True})
    assert on.json()["provider"]["enabled"] is True
    assert on.json()["approval_id"] is None
    assert flow.job()["status"] == "awaiting_approval"
    assert audit_actions(operator, "mock")[-2:] == ["provider.disabled", "provider.enabled"]


def test_trial_providers_need_an_approval(policy_flow) -> None:  # type: ignore[no-untyped-def]
    operator = policy_flow.operator
    first = operator.patch("/api/providers/test-trial", json={"enabled": True, "note": "try it"})
    assert first.status_code == 200
    approval_id = first.json()["approval_id"]
    assert approval_id is not None
    assert first.json()["provider"]["enabled"] is False
    assert first.json()["provider"]["pending_approval_id"] == approval_id
    second = operator.patch("/api/providers/test-trial", json={"enabled": True})
    assert second.json()["approval_id"] == approval_id  # no duplicate requests

    approval = operator.get(f"/api/approvals/{approval_id}").json()
    assert approval["action"] == "enable_trial_provider"
    assert "Trial credits can turn into charges" in approval["summary"]
    policy_flow.approve(approval_id)
    assert providers_by_id(operator)["test-trial"]["enabled"] is True
    assert "provider.enabled" in audit_actions(operator, "test-trial")
    job = policy_flow.job("test.any-provider", provider_id="test-trial")
    assert job["status"] == "awaiting_approval"


def test_rejected_trial_request_keeps_the_provider_off(policy_flow) -> None:  # type: ignore[no-untyped-def]
    operator = policy_flow.operator
    approval_id = operator.patch("/api/providers/test-trial", json={"enabled": True}).json()[
        "approval_id"
    ]
    policy_flow.decide(approval_id, "reject", "no billing risk this month")
    provider = providers_by_id(operator)["test-trial"]
    assert provider["enabled"] is False
    assert provider["pending_approval_id"] is None


# -- registry synchronisation -------------------------------------------------------------------


def test_start_up_registers_the_files(operator) -> None:  # type: ignore[no-untyped-def]
    workflows = {w["id"]: w for w in operator.get("/api/workflows").json()}
    assert {"mock.placeholder-image@1", "mock.narration@1"} <= set(workflows)
    image = workflows["mock.placeholder-image@1"]
    assert image["status"] == "active"
    assert image["source_path"] == "workflows/mock/placeholder-image.v1.json"
    assert len(image["checksum"]) == 64
    models = {m["id"]: m for m in operator.get("/api/models").json()}
    assert models["flux2-klein-9b"]["commercial_use"] == "non_commercial"
    assert "provider.registered" in audit_actions(operator, "kaggle-free")


def test_restart_keeps_data_and_operator_choices(  # type: ignore[no-untyped-def]
    home: Path, start_app, make_flow: Callable[[TestClient], Any]
) -> None:
    from accc.services.bootstrap import sync_from_files

    first = start_app()
    flow = make_flow(first)
    flow.operator.patch("/api/providers/mock", json={"enabled": False})
    project = flow.project(title="Survives restarts")
    start_app.stop(first)

    second = start_app()
    flow = make_flow(second)
    assert providers_by_id(flow.operator)["mock"]["enabled"] is False  # not switched back on
    assert flow.agent.get(f"/api/projects/{project['id']}").json()["title"] == "Survives restarts"
    report = sync_from_files(second.app.state.runtime)
    assert report.lines() == ["registries already up to date"]


def test_changed_facts_switch_a_provider_off(  # type: ignore[no-untyped-def]
    home: Path, start_app, make_flow: Callable[[TestClient], Any]
) -> None:
    start_app.stop(start_app())
    path = home / "config" / "providers.toml"
    text = path.read_text(encoding="utf-8")
    mock_block = text.index('id = "mock"')
    date_at = text.index("verified_on = ", mock_block)
    line_end = text.index("\n", date_at)
    path.write_text(text[:date_at] + "verified_on = 2026-01-01" + text[line_end:], encoding="utf-8")

    operator = make_flow(start_app()).operator
    assert operator.get("/api/providers/mock").json()["enabled"] is False
    events = operator.get("/api/audit", params={"subject_id": "mock"}).json()
    changed = next(e for e in events if e["action"] == "provider.facts_changed")
    assert changed["details"]["disabled_for_review"] is True


def test_removed_provider_is_flagged_and_switched_off(  # type: ignore[no-untyped-def]
    home: Path, start_app, make_flow: Callable[[TestClient], Any]
) -> None:
    start_app.stop(start_app())
    path = home / "config" / "providers.toml"
    blocks = re.split(r"(?=\n\[\[(?:providers|models)\]\])", path.read_text(encoding="utf-8"))
    kept = [b for b in blocks if 'id = "hf-zerogpu"' not in b]
    assert len(kept) == len(blocks) - 1
    path.write_text("".join(kept), encoding="utf-8")

    provider = make_flow(start_app()).operator.get("/api/providers/hf-zerogpu").json()
    assert (provider["in_config"], provider["enabled"]) == (False, False)


def test_workflow_versions_are_immutable(home: Path, start_app) -> None:  # type: ignore[no-untyped-def]
    start_app.stop(start_app())
    path = home / "workflows" / "mock" / "placeholder-image.v1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["description"] = "edited in place"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RegistryError, match="immutable"):
        start_app()


def test_new_versions_and_removed_files(  # type: ignore[no-untyped-def]
    home: Path, start_app, make_flow: Callable[[TestClient], Any]
) -> None:
    start_app.stop(start_app())
    folder = home / "workflows" / "mock"
    data = json.loads((folder / "placeholder-image.v1.json").read_text(encoding="utf-8"))
    data.update(version=2, description="version two")
    (folder / "placeholder-image.v2.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "placeholder-image.v1.json").unlink()

    flow = make_flow(start_app())
    workflows = {w["id"]: w["status"] for w in flow.operator.get("/api/workflows").json()}
    assert workflows["mock.placeholder-image@1"] == "deprecated"
    assert workflows["mock.placeholder-image@2"] == "active"
    assert flow.job("mock.placeholder-image")["workflow_id"] == "mock.placeholder-image@2"
    old = flow.create_job("mock.placeholder-image@1")
    assert old.status_code == 422
    assert "deprecated" in old.json()["detail"]["message"]
