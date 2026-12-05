"""Characters: designed on Kaggle, written as versions, approved by the operator (ADR-034)."""

from __future__ import annotations

import struct
import zlib
from typing import Any

from tests.conftest import Flow, sha256


def png(width: int = 6, height: int = 8, rgba: bool = True) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    pixel = b"\xf0\x8c\x1e\xff" if rgba else b"\xf0\x8c\x1e"
    raw = b"".join(b"\x00" + pixel * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6 if rgba else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def kids_channel(flow: Flow, name: str = "Pip and Friends") -> dict[str, Any]:
    return flow.channel(name=name, kind="kids", audience="made_for_kids")


def create_character(flow: Flow, channel_id: str, name: str = "Pip") -> dict[str, Any]:
    body = {
        "channel_id": channel_id,
        "name": name,
        "description": f"{name}, a small round blue robot with a yellow antenna and big kind eyes",
    }
    response = flow.agent.post("/api/characters", json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def run_pose_sheet(flow: Flow, poses: int = 3) -> list[dict[str, Any]]:
    """What the Kaggle worker returns: one sheet and its cut-outs. Returns the outputs."""
    response = flow.claim_response("kaggle-worker", ["kaggle-free"], engines=["diffusers"])
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["workflow"]["key"] == "image.character-sheet"
    files = [("sheet_take_1.png", "sheet", png(24, 8, rgba=False), {"take": 1})]
    files += [
        (f"pose_{i}_take_1.png", "character", png(), {"take": 1, "pose": i})
        for i in range(1, poses + 1)
    ]
    entries = []
    for name, role, content, metadata in files:
        assert flow.upload(manifest, name, content, role, "image/png").status_code == 201
        entries.append(
            {
                "filename": name,
                "role": role,
                "media_type": "image/png",
                "sha256": sha256(content),
                "size": len(content),
                "metadata": metadata,
            }
        )
    assert flow.complete(manifest, entries).status_code == 200
    return flow.agent.get("/api/assets", params={"job_id": manifest["job_id"]}).json()  # type: ignore[no-any-return]


def designed_character(flow: Flow, channel_id: str, name: str = "Pip") -> dict[str, Any]:
    """A character with an approved pose sheet (its cut-outs approved), but no version yet."""
    assert flow.operator.patch("/api/providers/kaggle-free", json={"enabled": True}).is_success
    character = create_character(flow, channel_id, name)
    job = flow.agent.post(
        f"/api/characters/{character['id']}/pose-sheets",
        json={"poses": ["standing and smiling", "waving hello", "surprised"], "takes": 1},
    ).json()
    flow.approve(job["approval_id"])
    assets = run_pose_sheet(flow)
    review = flow.get_job(job["id"])["approval_id"]
    pending = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    flow.approve(next(a["id"] for a in pending if a["action"] == "accept_result"))
    cut_outs = sorted((a for a in assets if a["role"] == "character"), key=lambda a: a["filename"])
    return {**character, "job": job, "cut_outs": cut_outs, "review": review}


def version_body(cut_outs: list[dict[str, Any]], **changes: Any) -> dict[str, Any]:
    names = ["standing", "waving", "surprised"]
    return {
        "description": "A small round blue robot with a yellow antenna and big kind eyes",
        "personality": "Curious and kind; asks lots of questions.",
        "palette": [
            {"name": "sky blue", "hex": "#5DADE2"},
            {"name": "sunny yellow", "hex": "#F7DC6F"},
        ],
        "voice": {"voice": "af_bella", "speed": 1.05},
        "poses": [{"name": n, "asset_id": a["id"]} for n, a in zip(names, cut_outs, strict=False)],
        **changes,
    }


def test_a_character_is_designed_versioned_and_approved(flow: Flow) -> None:
    channel = kids_channel(flow)
    made = designed_character(flow, channel["id"])
    assert made["status"] == "active" and made["current_version"] is None
    project = flow.agent.get(f"/api/projects/{made['design_project_id']}").json()
    assert project["format"] == "character" and project["title"] == "Character: Pip"
    clash = flow.agent.post(
        "/api/characters",
        json={"channel_id": channel["id"], "name": "PIP", "description": "x" * 12},
    )
    assert clash.status_code == 409 and clash.json()["detail"]["code"] == "character_exists"

    job = flow.get_job(made["job"]["id"])
    assert job["workflow_id"] == "image.character-sheet@1"
    assert job["project_id"] == made["design_project_id"]
    assert job["parameters"]["poses"] == ["standing and smiling", "waving hello", "surprised"]
    assert "picture book" in job["parameters"]["style"]  # the default style
    assert len(made["cut_outs"]) == 3

    created = flow.agent.post(
        f"/api/characters/{made['id']}/versions", json=version_body(made["cut_outs"])
    )
    assert created.status_code == 201, created.text
    version = created.json()
    assert (version["version"], version["status"]) == (1, "pending_approval")
    assert version["checks"] == [] and version["voice"] == {"voice": "af_bella", "speed": 1.05}
    assert version["poses"][1]["content_url"] == f"/api/assets/{made['cut_outs'][1]['id']}/content"

    approval = flow.operator.get(f"/api/approvals/{version['approval_id']}").json()
    assert approval["action"] == "approve_character" and approval["title"] == "Character: Pip v1"
    assert [p["name"] for p in approval["details"]["poses"]] == ["standing", "waving", "surprised"]
    assert approval["details"]["poses"][0]["media_type"] == "image/png"
    assert (
        flow.agent.post(
            f"/api/approvals/{version['approval_id']}/decision", json={"decision": "approve"}
        ).status_code
        == 403
    )
    flow.approve(version["approval_id"])
    character = flow.agent.get(f"/api/characters/{made['id']}").json()
    assert character["current_version"] == 1 and character["versions"][0]["status"] == "approved"

    # A second version waits; a third replaces it before anyone decides.
    second = flow.agent.post(
        f"/api/characters/{made['id']}/versions",
        json=version_body(made["cut_outs"][:1], personality="", palette=[]),
    ).json()
    assert {c["code"] for c in second["checks"]} == {"one_pose", "no_palette", "no_personality"}
    third = flow.agent.post(
        f"/api/characters/{made['id']}/versions", json=version_body(made["cut_outs"])
    ).json()
    versions = {
        v["version"]: v["status"]
        for v in flow.agent.get(f"/api/characters/{made['id']}").json()["versions"]
    }
    assert versions == {3: "pending_approval", 2: "superseded", 1: "approved"}
    cancelled = flow.operator.get(f"/api/approvals/{second['approval_id']}").json()
    assert cancelled["status"] == "cancelled"
    assert third["version"] == 3


def test_versions_use_only_approved_cut_outs_of_their_own_character(flow: Flow) -> None:
    channel = kids_channel(flow)
    made = designed_character(flow, channel["id"])
    url = f"/api/characters/{made['id']}/versions"
    sheet = next(
        a
        for a in flow.agent.get("/api/assets", params={"job_id": made["job"]["id"]}).json()
        if a["role"] == "sheet"
    )
    wrong_role = flow.agent.post(url, json=version_body([sheet]))
    assert wrong_role.status_code == 422 and wrong_role.json()["detail"]["code"] == "invalid_pose"
    twice = version_body(made["cut_outs"])
    twice["poses"][1]["name"] = "standing"
    assert flow.agent.post(url, json=twice).json()["detail"]["code"] == "duplicate_pose"

    other = designed_character(flow, channel["id"], name="Mo")
    borrowed = flow.agent.post(url, json=version_body(other["cut_outs"]))
    assert borrowed.status_code == 422 and "design project" in borrowed.json()["detail"]["message"]
    bad_voice = flow.agent.post(
        url, json=version_body(made["cut_outs"], voice={"voice": "am_adam"})
    )
    assert bad_voice.status_code == 422  # a low-graded voice is not offered

    # Relationships name characters of the same channel; the same voice gets a warning.
    first = flow.agent.post(
        f"/api/characters/{other['id']}/versions", json=version_body(other["cut_outs"])
    ).json()
    flow.approve(first["approval_id"])
    friends = version_body(
        made["cut_outs"], relationships=[{"character_id": other["id"], "relation": "best friend"}]
    )
    version = flow.agent.post(url, json=friends).json()
    assert version["relationships"] == [{"character_id": other["id"], "relation": "best friend"}]
    assert [c["code"] for c in version["checks"]] == ["same_voice"]
    approval = flow.operator.get(f"/api/approvals/{version['approval_id']}").json()
    assert approval["details"]["relationships"][0]["name"] == "Mo"
    elsewhere = create_character(flow, flow.channel()["id"], name="Zed")
    foreign = version_body(
        made["cut_outs"], relationships=[{"character_id": elsewhere["id"], "relation": "pen pal"}]
    )
    assert flow.agent.post(url, json=foreign).json()["detail"]["code"] == "invalid_relationship"


def test_only_the_operator_retires_a_character(flow: Flow) -> None:
    channel = kids_channel(flow)
    character = create_character(flow, channel["id"])
    url = f"/api/characters/{character['id']}"
    assert flow.agent.patch(url, json={"status": "retired"}).status_code == 403
    retired = flow.operator.patch(url, json={"status": "retired"}).json()
    assert retired["status"] == "retired"
    refused = flow.agent.post(f"{url}/pose-sheets", json={"poses": ["a", "b"]})
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "character_retired"
    listed = flow.agent.get(
        "/api/characters", params={"channel_id": channel["id"], "status": "active"}
    )
    assert listed.json() == []
    audit = {
        e["action"]
        for e in flow.operator.get("/api/audit", params={"subject_id": character["id"]}).json()
    }
    assert {"character.created", "character.retired"} <= audit
