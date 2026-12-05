"""Connecting channels to YouTube and private uploads, through the real API (ADR-031).

Google is played by ``tests.google_fake.FakeGoogle``; tokens go to an in-memory store.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from tests.conftest import AppStarter, Flow, runtime_of
from tests.google_fake import BASE, CLIENT_ID, CLIENT_SECRET, FakeGoogle
from tests.integration.test_editorial import finished_video

from accc.api.app import run_uploads
from accc.database.models import Asset
from accc.services import uploads
from accc.services.tokens import MemoryStore, token_key
from accc.services.youtube import Google, GoogleEndpoints


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


def with_google(client: TestClient, google: FakeGoogle) -> MemoryStore:
    runtime = runtime_of(client)
    store = MemoryStore()
    runtime.tokens = store
    runtime.google = Google(
        endpoints=GoogleEndpoints.stand_in(BASE), transport=google.transport, backoff_scale=0
    )
    return store


@pytest.fixture
def yt(start_app: AppStarter, make_flow: Callable[[TestClient], Flow], google: FakeGoogle) -> Flow:
    client = start_app(youtube_client_id=CLIENT_ID, youtube_client_secret=CLIENT_SECRET)
    with_google(client, google)
    return make_flow(client)


def store_of(flow: Flow) -> MemoryStore:
    return flow.runtime.tokens  # type: ignore[return-value]


def connect(flow: Flow, google: FakeGoogle, channel_id: str) -> str:
    """The operator connects a channel; returns where the browser lands afterwards."""
    started = flow.operator.post(f"/api/channels/{channel_id}/youtube/sign-in")
    assert started.status_code == 200, started.text
    answer = google.consent(started.json()["authorization_url"])
    # Google sends the browser back to http://127.0.0.1:<port> - the dashboard's root.
    landed = flow.client.get("/", params=answer, follow_redirects=False)
    assert landed.status_code == 303, landed.text
    assert landed.headers["cache-control"] == "no-store"
    return landed.headers["location"]  # type: ignore[no-any-return]


def approved_video(
    flow: Flow, synthetic: bool = True, music: bool = False, kids: bool = False
) -> dict[str, Any]:
    """A finished video, its checklist complete, approved by the operator."""
    made = finished_video(flow, music=music)
    video = made["video"]
    if kids:  # a kids channel: the checklist has more to confirm
        channel = made["project"]["channel_id"]
        flow.operator.patch(f"/api/channels/{channel}", json={"audience": "made_for_kids"})
    url = f"/api/assets/{video['id']}/editorial"
    keys = [i["key"] for i in flow.agent.get(url).json()["items"] if i["kind"] == "manual"]
    answers = {"answers": dict.fromkeys(keys, True), "synthetic_media": synthetic}
    assert flow.operator.put(url, json=answers).json()["complete"]
    pending = flow.operator.get("/api/approvals", params={"status": "pending"}).json()
    flow.approve(next(a["id"] for a in pending if a["action"] == "accept_result"))
    return {**made, "channel_id": made["project"]["channel_id"]}


def prepare(flow: Flow, video_id: str, **fields: Any) -> Any:
    body = {
        "asset_id": video_id,
        "title": "Why octopuses have three hearts",
        "description": "Two hearts for the gills, one for the body.",
        "tags": ["octopus", "ocean facts", "Octopus"],
        "category_id": 27,
        **fields,
    }
    return flow.agent.post("/api/uploads", json=body)


def ready_upload(flow: Flow, google: FakeGoogle, **kwargs: Any) -> dict[str, Any]:
    """An approved video on a connected channel, prepared and approved for upload."""
    made = approved_video(flow, **kwargs)
    connect(flow, google, made["channel_id"])
    prepared = prepare(flow, made["video"]["id"])
    assert prepared.status_code == 201, prepared.text
    flow.approve(prepared.json()["approval_id"])
    return {**made, "upload": prepared.json()}


def upload_of(flow: Flow, upload_id: str) -> dict[str, Any]:
    response = flow.agent.get(f"/api/uploads/{upload_id}")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


# -- connecting -----------------------------------------------------------------------------


def test_the_operator_connects_a_channel_and_no_token_leaves_the_store(
    yt: Flow, google: FakeGoogle
) -> None:
    channel = yt.channel()
    status = yt.agent.get("/api/youtube").json()
    assert status["configured"] is True and status["accounts"] == []
    assert status["redirect_uri"] == "http://127.0.0.1:8000"
    assert {"id": 27, "name": "Education"} in status["categories"]

    # Connecting an account is the operator's: the agent cannot start or end it.
    assert yt.agent.post(f"/api/channels/{channel['id']}/youtube/sign-in").status_code == 403
    landed = connect(yt, google, channel["id"])
    assert landed == f"/channels?youtube=connected&channel={channel['id']}"

    status = yt.agent.get("/api/youtube")
    account = status.json()["accounts"][0]
    assert account["youtube_title"] == "Ocean Facts" and account["status"] == "connected"
    assert account["youtube_handle"] == "@oceanfacts" and account["connected_by"] == "operator"
    refresh = store_of(yt).get(token_key(channel["id"]))
    assert refresh and refresh in google.refresh_tokens
    for token in [*google.refresh_tokens, *google.access_tokens]:
        assert token not in status.text
    audit = yt.operator.get("/api/audit", params={"subject_id": channel["id"]}).json()
    assert {"youtube.sign_in_started", "youtube.connected"} <= {e["action"] for e in audit}
    for event in audit:
        assert refresh not in str(event)

    assert yt.agent.delete(f"/api/channels/{channel['id']}/youtube").status_code == 403
    assert yt.operator.delete(f"/api/channels/{channel['id']}/youtube").status_code == 204
    assert google.revoked == [refresh] and store_of(yt).get(token_key(channel["id"])) is None
    assert yt.agent.get("/api/youtube").json()["accounts"] == []
    assert yt.operator.delete(f"/api/channels/{channel['id']}/youtube").status_code == 404


def test_only_a_fresh_sign_in_the_operator_started_completes(yt: Flow, google: FakeGoogle) -> None:
    channel = yt.channel()
    started = yt.operator.post(f"/api/channels/{channel['id']}/youtube/sign-in").json()
    answer = google.consent(started["authorization_url"])

    forged = yt.client.get("/", params={**answer, "state": "made-up"}, follow_redirects=False)
    assert forged.headers["location"] == "/channels?youtube=expired"
    landed = yt.client.get("/api/youtube/callback", params=answer, follow_redirects=False)
    assert landed.headers["location"].startswith("/channels?youtube=connected")
    again = yt.client.get("/api/youtube/callback", params=answer, follow_redirects=False)
    assert again.headers["location"] == "/channels?youtube=expired"  # used once

    started = yt.operator.post(f"/api/channels/{channel['id']}/youtube/sign-in").json()
    state = parse_qs(urlsplit(started["authorization_url"]).query)["state"][0]
    denied = yt.client.get(
        "/", params={"state": state, "error": "access_denied"}, follow_redirects=False
    )
    assert denied.headers["location"] == f"/channels?youtube=denied&channel={channel['id']}"

    google.channel = None  # a Google account without a YouTube channel
    started = yt.operator.post(f"/api/channels/{channel['id']}/youtube/sign-in").json()
    landed = yt.client.get(
        "/", params=google.consent(started["authorization_url"]), follow_redirects=False
    )
    assert landed.headers["location"] == f"/channels?youtube=no_channel&channel={channel['id']}"

    # The dashboard's own root still serves the dashboard.
    assert yt.client.get("/", params={"state": "x"}).status_code == 200


def test_without_an_oauth_client_youtube_is_not_configured(
    start_app: AppStarter, make_flow: Callable[[TestClient], Flow], google: FakeGoogle
) -> None:
    client = start_app()
    with_google(client, google)
    flow = make_flow(client)
    channel = flow.channel()
    assert flow.agent.get("/api/youtube").json()["configured"] is False
    refused = flow.operator.post(f"/api/channels/{channel['id']}/youtube/sign-in")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "youtube_not_configured"
    assert "ACCC_YOUTUBE_CLIENT_ID" in refused.json()["detail"]["message"]


# -- uploads ---------------------------------------------------------------------------------


def test_an_approved_video_goes_up_privately_after_the_operators_approval(
    yt: Flow, google: FakeGoogle
) -> None:
    made = approved_video(yt, synthetic=True, music=True)
    video = made["video"]

    refused = prepare(yt, video["id"])
    assert (
        refused.status_code == 409 and refused.json()["detail"]["code"] == "youtube_not_connected"
    )
    connect(yt, google, made["channel_id"])

    bad = prepare(yt, video["id"], title="The <best> octopus")
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_metadata"
    prepared = prepare(yt, video["id"])
    assert prepared.status_code == 201, prepared.text
    upload = prepared.json()
    assert upload["status"] == "awaiting_approval" and upload["privacy"] == "private"
    assert upload["tags"] == ["octopus", "ocean facts"]  # the repeat is dropped
    assert upload["description"].endswith("Calm piano by Example (CC BY 4.0)")  # the credit line
    assert upload["made_for_kids"] is False and upload["synthetic_media"] is True
    assert upload["youtube_title"] == "Ocean Facts" and upload["studio_url"] is None
    twice = prepare(yt, video["id"])
    assert twice.status_code == 409 and twice.json()["detail"]["code"] == "already_uploading"

    approval = yt.operator.get(f"/api/approvals/{upload['approval_id']}").json()
    assert approval["action"] == "upload_private" and approval["status"] == "pending"
    assert approval["details"]["privacy"] == "private"
    assert approval["details"]["youtube_channel"] == "Ocean Facts"
    assert approval["details"]["category"] == "27 Education"
    assert yt.decide(upload["approval_id"]).status_code == 200  # the agent cannot: operator only
    assert upload_of(yt, upload["id"])["status"] == "queued"

    assert run_uploads(yt.runtime) is True
    done = upload_of(yt, upload["id"])
    assert done["status"] == "uploaded", done
    assert done["youtube_video_id"] == "vid00000001" and done["bytes_sent"] == video["size_bytes"]
    assert done["studio_url"] == "https://studio.youtube.com/video/vid00000001/edit"
    assert done["youtube_state"]["privacyStatus"] == "private" and done["error_code"] is None

    sent = google.uploads[0]
    assert sent["content"] == yt.agent.get(video["content_url"]).content  # byte for byte
    assert sent["metadata"]["status"]["privacyStatus"] == "private"
    assert sent["metadata"]["status"]["containsSyntheticMedia"] is True
    assert sent["metadata"]["status"]["selfDeclaredMadeForKids"] is False
    assert sent["metadata"]["snippet"]["title"] == "Why octopuses have three hearts"
    assert sent["metadata"]["snippet"]["categoryId"] == "27"
    assert run_uploads(yt.runtime) is False  # nothing else waiting

    # YouTube's processing is followed until it finishes.
    checked = yt.agent.post(f"/api/uploads/{upload['id']}/check").json()
    assert checked["youtube_state"]["processingStatus"] == "processing"
    google.process("vid00000001")
    checked = yt.agent.post(f"/api/uploads/{upload['id']}/check").json()
    assert checked["youtube_state"]["uploadStatus"] == "processed"
    assert yt.operator.post(f"/api/uploads/{upload['id']}/cancel").status_code == 409

    events = {
        e["action"]
        for e in yt.operator.get("/api/audit", params={"subject_id": upload["id"]}).json()
    }
    assert {"upload.prepared", "approval.approved", "upload.started", "upload.finished"} <= events


def test_a_made_for_kids_channel_and_the_ai_label_reach_youtube(
    yt: Flow, google: FakeGoogle
) -> None:
    made = approved_video(yt, synthetic=False, kids=True)
    connect(yt, google, made["channel_id"])
    upload = prepare(yt, made["video"]["id"]).json()
    assert upload["made_for_kids"] is True and upload["synthetic_media"] is False
    yt.approve(upload["approval_id"])
    run_uploads(yt.runtime)
    status = google.uploads[0]["metadata"]["status"]
    assert status["selfDeclaredMadeForKids"] is True and status["containsSyntheticMedia"] is False
    assert status["privacyStatus"] == "private"


def test_only_an_approved_video_with_a_complete_checklist_can_be_prepared(
    yt: Flow, google: FakeGoogle
) -> None:
    made = finished_video(yt)  # waiting for the operator's review
    connect(yt, google, made["project"]["channel_id"])
    refused = prepare(yt, made["video"]["id"])
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "video_not_approved"
    report = next(
        a
        for a in yt.agent.get("/api/assets", params={"job_id": made["job"]["id"]}).json()
        if a["role"] == "report"
    )
    not_video = prepare(yt, report["id"])
    assert not_video.status_code == 422 and not_video.json()["detail"]["code"] == "not_a_video"
    assert (
        yt.agent.post("/api/uploads", json={"asset_id": "ast_missing", "title": "t"}).status_code
        == 404
    )


def test_the_operator_can_reject_or_cancel_and_prepare_again(yt: Flow, google: FakeGoogle) -> None:
    made = approved_video(yt)
    connect(yt, google, made["channel_id"])
    first = prepare(yt, made["video"]["id"]).json()
    assert yt.decide(first["approval_id"], "reject", "better title please").status_code == 200
    assert upload_of(yt, first["id"])["status"] == "rejected"

    second = prepare(yt, made["video"]["id"], title="Three hearts, blue blood").json()
    assert yt.agent.post(f"/api/uploads/{second['id']}/cancel").status_code == 403
    cancelled = yt.operator.post(f"/api/uploads/{second['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    approval = yt.operator.get(f"/api/approvals/{second['approval_id']}").json()
    assert approval["status"] == "cancelled"
    assert run_uploads(yt.runtime) is False and not google.uploads

    third = prepare(yt, made["video"]["id"])
    assert third.status_code == 201


def test_temporary_failures_resume_or_retry_later_and_then_stop(
    yt: Flow, google: FakeGoogle, clock: Any
) -> None:
    upload = ready_upload(yt, google)["upload"]

    # A dropped connection during the upload resumes within the same run.
    google.fail("PUT /upload/session", drop=True)
    run_uploads(yt.runtime)
    done = upload_of(yt, upload["id"])
    assert done["status"] == "uploaded" and done["attempts"] == 1
    assert len(google.uploads) == 1

    # Google keeps failing to open the upload: tried again later, then it stops.
    other = ready_upload(yt, google)["upload"]
    google.fail("POST /upload/youtube/v3/videos", times=5, status=503)
    for attempt, wait in enumerate([60, 300, 900, 3600], start=1):
        assert run_uploads(yt.runtime) is True
        state = upload_of(yt, other["id"])
        assert state["status"] == "queued" and state["attempts"] == attempt
        assert "trying again in" in state["error_message"] and state["error_code"] == "unavailable"
        assert run_uploads(yt.runtime) is False  # not yet
        clock.advance(wait + 1)
    assert run_uploads(yt.runtime) is True
    failed = upload_of(yt, other["id"])
    assert failed["status"] == "failed" and failed["attempts"] == 5 and failed["finished_at"]

    # The operator retries once Google is back; the approval still stands.
    assert yt.agent.post(f"/api/uploads/{other['id']}/retry").status_code == 403
    retried = yt.operator.post(f"/api/uploads/{other['id']}/retry").json()
    assert retried["status"] == "queued" and retried["attempts"] == 0
    run_uploads(yt.runtime)
    assert upload_of(yt, other["id"])["status"] == "uploaded"


def test_quota_and_refused_sign_ins_stop_with_a_clear_message(yt: Flow, google: FakeGoogle) -> None:
    made = ready_upload(yt, google)
    upload = made["upload"]
    google.fail("POST /upload/youtube/v3/videos", status=403, reason="uploadLimitExceeded")
    run_uploads(yt.runtime)
    state = upload_of(yt, upload["id"])
    assert state["status"] == "failed" and state["error_code"] == "quota_exceeded"
    assert "midnight Pacific Time" in state["error_message"]

    # The operator removed the app's access in their Google account.
    google.refresh_tokens.clear()
    yt.operator.post(f"/api/uploads/{upload['id']}/retry")
    run_uploads(yt.runtime)
    state = upload_of(yt, upload["id"])
    assert state["status"] == "failed" and state["error_code"] == "reconnect_needed"
    account = yt.agent.get("/api/youtube").json()["accounts"][0]
    assert account["status"] == "reconnect_needed" and "invalid_grant" in account["status_message"]
    refused = yt.operator.post(f"/api/uploads/{upload['id']}/retry")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "reconnect_needed"

    connect(yt, google, made["channel_id"])  # connecting again repairs it
    assert yt.agent.get("/api/youtube").json()["accounts"][0]["status"] == "connected"
    assert yt.operator.post(f"/api/uploads/{upload['id']}/retry").status_code == 200
    run_uploads(yt.runtime)
    assert upload_of(yt, upload["id"])["status"] == "uploaded"


def test_a_different_youtube_channel_needs_a_new_upload(yt: Flow, google: FakeGoogle) -> None:
    made = approved_video(yt)
    connect(yt, google, made["channel_id"])
    upload = prepare(yt, made["video"]["id"]).json()
    google.channel = {"id": "UCanotherchannel00000000", "snippet": {"title": "Other"}}
    connect(yt, google, made["channel_id"])  # the operator picked another channel this time
    refused = yt.decide(upload["approval_id"])
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "youtube_changed"
    assert upload_of(yt, upload["id"])["status"] == "awaiting_approval"


def test_a_stop_during_an_upload_puts_it_back_in_the_queue(yt: Flow, google: FakeGoogle) -> None:
    upload = ready_upload(yt, google)["upload"]
    google.fail("PUT /upload/session", drop=True)
    yt.runtime.stopping.set()  # the server is shutting down while the connection is down
    run_uploads(yt.runtime)
    state = upload_of(yt, upload["id"])
    assert state["status"] == "queued" and "stopped during the upload" in state["error_message"]
    yt.runtime.stopping.clear()

    with yt.runtime.db.write() as session:  # as if the process had died mid-upload
        row = uploads.get_upload(session, upload["id"])
        row.status = "uploading"
    assert uploads.recover_interrupted(yt.runtime) == 1
    assert upload_of(yt, upload["id"])["status"] == "queued"
    run_uploads(yt.runtime)
    assert upload_of(yt, upload["id"])["status"] == "uploaded"


def test_a_changed_video_file_is_never_uploaded(yt: Flow, google: FakeGoogle) -> None:
    made = ready_upload(yt, google)
    with yt.runtime.db.read() as session:
        asset = session.get(Asset, made["video"]["id"])
        assert asset is not None
        path = yt.runtime.settings.media_path / asset.stored_path
    path.write_bytes(path.read_bytes() + b"tampered")
    run_uploads(yt.runtime)
    state = upload_of(yt, made["upload"]["id"])
    assert state["status"] == "failed" and state["error_code"] == "file_changed"
    assert not google.uploads


def test_the_daily_limit_holds_further_uploads(
    yt: Flow, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uploads, "DAILY_UPLOADS", 1)
    first = ready_upload(yt, google)["upload"]
    second = ready_upload(yt, google)["upload"]
    assert run_uploads(yt.runtime) is True
    assert run_uploads(yt.runtime) is False
    held = upload_of(yt, second["id"])
    assert upload_of(yt, first["id"])["status"] == "uploaded"
    assert held["status"] == "queued" and "daily limit" in held["error_message"]
    assert held["next_attempt_at"] is not None
