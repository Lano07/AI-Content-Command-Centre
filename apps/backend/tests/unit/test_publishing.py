"""Publishing rules, the token store, sign-in state and the YouTube client (ADR-031)."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from tests.google_fake import BASE, CLIENT_ID, CLIENT_SECRET, FakeGoogle

from accc.domain.publishing import (
    metadata_problems,
    tags_length,
    video_resource,
    with_credits,
)
from accc.services import tokens
from accc.services.tokens import KeyringStore, MemoryStore, TokenStoreError, token_key
from accc.services.youtube import (
    SCOPES,
    GoogleEndpoints,
    OAuthClient,
    YouTubeError,
    authorization_url,
    exchange_code,
    my_channel,
    pkce_pair,
    refresh_access,
    start_upload,
    upload_video,
)
from accc.services.youtube_signin import LIFETIME_SECONDS, MAX_PENDING, SignIns

ENDPOINTS = GoogleEndpoints.stand_in(BASE)
CLIENT = OAuthClient(CLIENT_ID, CLIENT_SECRET)
CHUNK = 256 * 1024


def resource(**changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "title": "Why octopuses have three hearts",
        "description": "Three hearts, blue blood.",
        "tags": ["octopus", "ocean facts"],
        "category_id": 27,
        "made_for_kids": False,
        "synthetic_media": True,
        "language": "en",
    }
    values.update(changes)
    return video_resource(**values)  # type: ignore[arg-type]


# -- metadata -------------------------------------------------------------------------


def test_metadata_follows_youtubes_limits() -> None:
    assert metadata_problems("A title", "A description", ["a", "b c"], 24) == []
    problems = metadata_problems(" ", "x" * 5001, [""], 99)
    assert "the title is empty" in problems
    assert any("5001 bytes" in p for p in problems)
    assert "a tag is empty" in problems
    assert any("category 99" in p for p in problems)
    assert any("101 characters" in p for p in metadata_problems("t" * 101, "", [], 24))
    # The description limit counts bytes: 2,000 two-byte letters are 4,000 bytes; 2,600 are not.
    assert metadata_problems("t", "é" * 2000, [], 24) == []
    assert metadata_problems("t", "é" * 2600, [], 24)
    angle = metadata_problems("Best <ever>", "a > b", ["x<y", "a,b"], 24)
    assert any("title contains < or >" in p for p in angle)
    assert any("description contains" in p for p in angle)
    assert any("tags may not contain" in p for p in angle)


def test_tag_length_counts_quotes_and_commas_like_youtube() -> None:
    assert tags_length([]) == 0
    assert tags_length(["fox"]) == 3
    assert tags_length(["fox", "red fox"]) == 3 + 1 + 9  # "red fox" counts with its quotes
    many = ["tag" + str(i) for i in range(100)]
    assert tags_length(many) > 500 and metadata_problems("t", "", many, 24)


def test_credits_are_added_once_at_the_end() -> None:
    credit = "Calm piano by Example (CC BY 4.0)"
    assert with_credits("About octopuses.", [credit]) == f"About octopuses.\n\n{credit}"
    assert with_credits(f"About octopuses.\n\n{credit}", [credit]).count(credit) == 1
    assert with_credits("", [credit, ""]) == credit
    assert with_credits("Just text", []) == "Just text"


def test_the_upload_body_is_always_private() -> None:
    body = resource()
    assert body["status"] == {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": True,
        "embeddable": True,
        "license": "youtube",
    }
    snippet = body["snippet"]
    assert snippet["categoryId"] == "27" and snippet["tags"] == ["octopus", "ocean facts"]  # type: ignore[index]
    assert "tags" not in resource(tags=[])["snippet"]  # type: ignore[operator]
    kids = resource(made_for_kids=True, synthetic_media=False)["status"]
    assert kids["selfDeclaredMadeForKids"] is True and kids["containsSyntheticMedia"] is False  # type: ignore[index]


# -- tokens and sign-in state ---------------------------------------------------------------


def test_the_memory_store_and_token_names() -> None:
    store = MemoryStore()
    store.set(token_key("chn_1"), "secret")
    assert store.get("youtube-refresh-token:chn_1") == "secret"
    store.delete(token_key("chn_1"))
    store.delete(token_key("chn_1"))  # already gone is fine
    assert store.get(token_key("chn_1")) is None


def test_the_keyring_store_says_when_no_credential_store_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import keyring
    from keyring.backends.fail import Keyring as Unavailable

    monkeypatch.setattr(keyring, "get_keyring", lambda: Unavailable())
    store = KeyringStore()
    for call in (lambda: store.get("k"), lambda: store.set("k", "v"), lambda: store.delete("k")):
        with pytest.raises(TokenStoreError, match="Windows Credential Manager"):
            call()
    assert tokens.SERVICE == "AI Content Command Centre"


def test_sign_ins_are_single_use_and_expire() -> None:
    now = [1000.0]
    sign_ins = SignIns(clock=lambda: now[0])
    state = sign_ins.start("chn_1", "verifier", "http://127.0.0.1:8000", "operator")
    assert len(state) >= 40
    found = sign_ins.finish(state)
    assert found is not None and found.channel_id == "chn_1" and "verifier" not in repr(found)
    assert sign_ins.finish(state) is None  # used once
    late = sign_ins.start("chn_1", "v", "http://127.0.0.1:8000", "operator")
    now[0] += LIFETIME_SECONDS + 1
    assert sign_ins.finish(late) is None  # expired
    states = [sign_ins.start(f"chn_{i}", "v", "r", "operator") for i in range(MAX_PENDING + 1)]
    assert sign_ins.finish(states[0]) is None  # the oldest made room
    assert sign_ins.finish(states[-1]) is not None


# -- sign-in -------------------------------------------------------------------------------


def test_pkce_and_the_consent_address() -> None:
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128 and re.fullmatch(r"[A-Za-z0-9._~-]+", verifier)
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert challenge == expected.decode()
    assert pkce_pair()[0] != verifier

    url = authorization_url(ENDPOINTS, CLIENT_ID, "http://127.0.0.1:8000", "the-state", challenge)
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith(f"{BASE}/o/oauth2/v2/auth?")
    assert query == {
        "client_id": CLIENT_ID,
        "redirect_uri": "http://127.0.0.1:8000",
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "state": "the-state",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account consent",
    }
    # Only these two scopes: neither can edit, publish or delete a video already on YouTube.
    assert SCOPES == (
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
    )
    assert CLIENT_SECRET not in repr(CLIENT)


def signed_in(google: FakeGoogle) -> tuple[httpx2.Client, str]:
    """A client and an access token from a completed sign-in."""
    verifier, challenge = pkce_pair()
    url = authorization_url(ENDPOINTS, CLIENT_ID, "http://127.0.0.1:8000", "s", challenge)
    code = google.consent(url)["code"]
    http = httpx2.Client(transport=google.transport)
    grant = exchange_code(http, ENDPOINTS, CLIENT, code, verifier, "http://127.0.0.1:8000")
    assert grant.refresh_token and grant.refresh_token in google.refresh_tokens
    assert grant.access_token not in repr(grant) and grant.refresh_token not in repr(grant)
    return http, grant.access_token


def test_the_code_exchange_needs_the_verifier_and_every_scope() -> None:
    google = FakeGoogle()
    http, access = signed_in(google)
    assert my_channel(http, ENDPOINTS, access).title == "Ocean Facts"

    _, challenge = pkce_pair()
    code = google.consent(authorization_url(ENDPOINTS, CLIENT_ID, "r", "s", challenge))["code"]
    with pytest.raises(YouTubeError) as wrong:
        exchange_code(http, ENDPOINTS, CLIENT, code, "not-the-verifier-" * 3, "r")
    assert wrong.value.code == "reconnect_needed"

    google.granted_scope = SCOPES[0]  # the operator unticked the read-only permission
    verifier, challenge = pkce_pair()
    code = google.consent(authorization_url(ENDPOINTS, CLIENT_ID, "r", "s", challenge))["code"]
    with pytest.raises(YouTubeError, match=r"did not grant youtube\.readonly"):
        exchange_code(http, ENDPOINTS, CLIENT, code, verifier, "r")

    google.channel = None
    with pytest.raises(YouTubeError) as none:
        my_channel(http, ENDPOINTS, access)
    assert none.value.code == "no_channel"


def test_refresh_and_googles_refusals_in_plain_words() -> None:
    google = FakeGoogle()
    http, _ = signed_in(google)
    refresh = next(iter(google.refresh_tokens))
    assert refresh_access(http, ENDPOINTS, CLIENT, refresh).access_token in google.access_tokens
    with pytest.raises(YouTubeError) as revoked:
        refresh_access(http, ENDPOINTS, CLIENT, "refresh-revoked")
    assert revoked.value.code == "reconnect_needed" and "invalid_grant" in revoked.value.message
    assert "refresh-revoked" not in revoked.value.message

    cases = {
        (403, "quotaExceeded"): ("quota_exceeded", False),
        (403, "uploadLimitExceeded"): ("quota_exceeded", False),
        (403, "rateLimitExceeded"): ("unavailable", True),
        (503, ""): ("unavailable", True),
        (500, ""): ("unavailable", True),
        (400, "invalidTitle"): ("refused", False),
    }
    for (status, reason), (code, retryable) in cases.items():
        google.fail("GET /youtube/v3/channels", status=status, reason=reason)
        with pytest.raises(YouTubeError) as refused:
            my_channel(http, ENDPOINTS, next(iter(google.access_tokens)))
        assert (refused.value.code, refused.value.retryable) == (code, retryable), (status, reason)
        assert "<b>" not in refused.value.message  # Google's HTML is reduced to plain text
    with pytest.raises(YouTubeError) as unauthorised:
        my_channel(http, ENDPOINTS, "access-unknown")
    assert unauthorised.value.code == "reconnect_needed"


# -- resumable upload ------------------------------------------------------------------------


@pytest.fixture
def video(tmp_path: Path) -> Path:
    path = tmp_path / "video.mp4"
    path.write_bytes(bytes(range(256)) * 4100)  # 1,049,600 bytes: four full chunks and a bit
    return path


def upload(
    google: FakeGoogle, video: Path, **kwargs: object
) -> tuple[dict[str, object], list[int]]:
    http, access = signed_in(google)
    progress: list[int] = []
    pauses: list[float] = []
    result = upload_video(
        http,
        ENDPOINTS,
        lambda: access,
        resource(),
        video,
        "video/mp4",
        on_progress=progress.append,
        chunk_bytes=CHUNK,
        sleep=pauses.append,
        **kwargs,  # type: ignore[arg-type]
    )
    return result, [*progress, -len(pauses)]


def test_a_video_goes_up_in_chunks(video: Path) -> None:
    google = FakeGoogle()
    result, progress = upload(google, video)
    assert result["id"] == "vid00000001" and result["status"]["privacyStatus"] == "private"  # type: ignore[index]
    assert google.uploads[0]["content"] == video.read_bytes()
    assert progress == [CHUNK, 2 * CHUNK, 3 * CHUNK, 4 * CHUNK, 0]  # no pauses
    sent = [r for r in google.requests if r.startswith("PUT")]
    assert len(sent) == 5


def test_an_upload_resumes_after_a_dropped_connection_or_a_5xx(video: Path) -> None:
    google = FakeGoogle()
    google.fail("PUT /upload/session", drop=True)  # first chunk: nothing arrives
    google.fail("PUT /upload/session", status=503)  # the status question fails too
    result, progress = upload(google, video)
    assert google.uploads[0]["content"] == video.read_bytes() and result["id"]
    assert progress[-1] == -2  # waited twice before resuming

    # The last chunk arrived but its answer was lost: asking the session finds the video.
    google = FakeGoogle()
    original = google.handle

    def lose_last_answer(request: httpx2.Request) -> httpx2.Response:
        if request.headers.get("content-range", "").startswith(f"bytes {4 * CHUNK}-"):
            google.handle = original  # only once
            original(request)
            raise httpx2.ReadError("answer lost", request=request)
        return original(request)

    google.handle = lose_last_answer  # type: ignore[method-assign]
    result, _ = upload(google, video)
    assert len(google.uploads) == 1 and google.uploads[0]["content"] == video.read_bytes()


def test_an_upload_gives_up_after_repeated_failures(video: Path) -> None:
    google = FakeGoogle()
    google.fail("PUT /upload/session", times=30, status=503)
    with pytest.raises(YouTubeError) as failed:
        upload(google, video)
    assert failed.value.code == "unavailable" and failed.value.retryable
    assert not google.uploads

    google = FakeGoogle()
    google.fail("PUT /upload/session", status=400, reason="invalidMetadata")
    with pytest.raises(YouTubeError) as refused:
        upload(google, video)
    assert refused.value.code == "refused" and not refused.value.retryable


def test_an_expired_session_is_reported(video: Path) -> None:
    google = FakeGoogle()
    google.fail("PUT /upload/session", drop=True)
    google.fail("PUT /upload/session", status=404, reason="notFound")
    with pytest.raises(YouTubeError) as expired:
        upload(google, video)
    assert expired.value.code == "session_expired"


def test_nothing_but_a_private_upload_can_start(video: Path) -> None:
    google = FakeGoogle()
    http, access = signed_in(google)
    public = resource()
    public["status"] = {**public["status"], "privacyStatus": "public"}  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="always private"):
        start_upload(http, ENDPOINTS, access, public, 10, "video/mp4")
    with pytest.raises(ValueError, match="256 KiB"):
        upload_video(
            http, ENDPOINTS, lambda: access, resource(), video, "video/mp4", chunk_bytes=1000
        )
    assert not google.sessions
