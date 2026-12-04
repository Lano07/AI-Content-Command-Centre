"""The creative library: music with recorded licences (ADR-027)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from tests.conftest import sha256
from tests.integration.test_pipeline_production import (
    approve_pending,
    run_fake_narration,
    storyboarded_project,
    wav_bytes,
)

META = {
    "title": "Calm piano",
    "licence": "CC BY 4.0",
    "commercial_use": "allowed",
    "source_url": "https://example.org/calm-piano",
    "attribution": "Calm piano by Example (CC BY 4.0)",
    "verified_on": "2026-12-01",
}


def upload(client: Any, meta: dict[str, Any], content: bytes, **headers: str) -> Any:
    sent = {"Content-Type": "audio/wav", "X-ACCC-SHA256": sha256(content), **headers}
    return client.put(
        f"/api/library/files/calm.wav?meta={quote(json.dumps(meta))}", content=content, headers=sent
    )


def add_track(flow: Any, **meta: Any) -> dict[str, Any]:
    response = upload(flow.operator, {**META, **meta}, wav_bytes(2.0))
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def test_the_operator_adds_tracks_with_their_licence(flow) -> None:  # type: ignore[no-untyped-def]
    content = wav_bytes(2.0)
    assert upload(flow.agent, META, content).status_code == 403
    response = upload(flow.operator, META, content)
    assert response.status_code == 201, response.text
    item = response.json()
    assert (item["kind"], item["status"], item["licence"]) == ("music", "active", "CC BY 4.0")
    assert item["sha256"] == sha256(content) and item["size_bytes"] == len(content)
    served = flow.agent.get(item["content_url"])
    assert served.status_code == 200 and served.content == content
    assert "sandbox" in served.headers["content-security-policy"]
    assert [i["id"] for i in flow.agent.get("/api/library").json()] == [item["id"]]

    bad_type = upload(flow.operator, META, content, **{"Content-Type": "text/plain"})
    assert bad_type.status_code == 422
    missing = upload(flow.operator, {k: v for k, v in META.items() if k != "licence"}, content)
    assert missing.status_code == 422 and missing.json()["detail"]["code"] == "invalid_meta"
    corrupt = upload(flow.operator, META, content, **{"X-ACCC-SHA256": "0" * 64})
    assert corrupt.status_code == 422
    not_audio = upload(flow.operator, META, b"RIFF....not a wave file at all")
    assert not_audio.status_code == 422
    # Failed uploads leave nothing behind.
    assert len(flow.agent.get("/api/library").json()) == 1
    folders = list((flow.runtime.settings.media_path / "library").iterdir())
    assert [f.name for f in folders] == [item["id"]]

    retired = flow.operator.patch(f"/api/library/{item['id']}", json={"status": "retired"})
    assert retired.json()["status"] == "retired"
    assert flow.agent.patch(f"/api/library/{item['id']}", json={"notes": "x"}).status_code == 403


def test_tracks_join_projects_only_when_the_licence_allows(flow) -> None:  # type: ignore[no-untyped-def]
    free = flow.project(channel_id=flow.channel()["id"])
    paid = flow.project(channel_id=flow.channel(monetised=True)["id"])
    allowed = add_track(flow)
    non_commercial = add_track(flow, title="NC song", commercial_use="non_commercial")
    unknown = add_track(flow, title="Who knows", commercial_use="unknown")
    unchecked = add_track(flow, title="Unchecked", verified_on=None)

    def add(project: dict[str, Any], item: dict[str, Any]) -> Any:
        return flow.agent.post(
            f"/api/projects/{project['id']}/music", json={"library_item_id": item["id"]}
        )

    asset = add(paid, allowed).json()
    assert (asset["role"], asset["status"], asset["job_id"]) == ("music", "approved", None)
    assert asset["metadata"]["attribution"].startswith("Calm piano")
    assert flow.agent.get(asset["content_url"]).content == wav_bytes(2.0)

    refused = add(paid, non_commercial)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "licence_refused"
    assert add(paid, unchecked).status_code == 422
    assert add(free, unknown).status_code == 422  # unknown is refused everywhere
    warned = add(free, non_commercial).json()
    assert warned["metadata"]["warnings"][0]["code"] == "library_licence_limited"

    flow.operator.patch(f"/api/library/{allowed['id']}", json={"status": "retired"})
    assert add(free, allowed).json()["detail"]["code"] == "retired"


def test_jobs_check_the_music_licence_again(flow) -> None:  # type: ignore[no-untyped-def]
    for provider in ("local-cpu", "mock"):
        assert flow.operator.patch(f"/api/providers/{provider}", json={"enabled": True}).is_success
    made = storyboarded_project(flow)
    project = made["project"]
    track = add_track(flow, title="NC song", commercial_use="non_commercial")
    music = flow.agent.post(
        f"/api/projects/{project['id']}/music", json={"library_item_id": track["id"]}
    ).json()
    production = flow.agent.post(
        f"/api/storyboards/{made['storyboard']['id']}/produce",
        json={"images": "placeholder", "music_asset_id": music["id"]},
    ).json()
    assert production["settings"]["music_asset_id"] == music["id"]
    approve_pending(flow)
    run_fake_narration(flow, word_count=23)
    for _ in range(3):
        flow.run_job(flow.claim())
    approve_pending(flow)

    # The channel becomes monetised before the render: the non-commercial track is refused.
    flow.operator.patch(f"/api/channels/{project['channel_id']}", json={"monetised": True})
    rendered = flow.agent.post(f"/api/productions/{production['id']}/render", json={}).json()
    job = flow.get_job(rendered["render_job_id"])
    assert job["status"] == "blocked_by_policy"
    assert "library_licence_refused" in [r["code"] for r in job["policy_reasons"]]
    assert job["inputs"][-1] == {"role": "music", "asset_id": music["id"]}
