"""Google sign-in and the YouTube Data API: only what private uploads need (ADR-031).

- Sign-in is Google's flow for desktop apps: the operator's own browser, a loopback redirect
  back to this server (``http://127.0.0.1:<port>``, the form Google documents) and PKCE, so
  an intercepted code is useless without the verifier this server keeps.
- Two scopes: ``youtube.upload`` adds videos; ``youtube.readonly`` shows which channel is
  connected and how an upload is processing. Neither can edit, publish or delete a video
  that is already on YouTube: making a video public stays in YouTube Studio, by hand.
- Uploads use YouTube's resumable protocol in chunks, so a dropped connection resumes
  where it stopped instead of starting again.

Nothing here touches the database or the credential store; the services that call these
functions decide what to keep. Tokens never appear in errors, logs or ``repr``.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx2

SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
#: Bytes per upload request. YouTube wants a multiple of 256 KiB (except the last chunk).
CHUNK_BYTES = 8 * 1024 * 1024
#: HTTP statuses YouTube's upload guide says to retry with exponential backoff.
RETRY_STATUSES = frozenset({500, 502, 503, 504})
#: Reasons that mean the project's daily quota is used up (it resets at midnight Pacific Time).
QUOTA_REASONS = frozenset({"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"})
#: Short-term limits: waiting a little and trying again is enough.
RATE_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
#: How many times one upload resumes its session after a dropped connection or a 5xx.
RESUME_TRIES = 5


@dataclass(frozen=True)
class GoogleEndpoints:
    authorize: str = "https://accounts.google.com/o/oauth2/v2/auth"
    token: str = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL, not a secret
    revoke: str = "https://oauth2.googleapis.com/revoke"
    api: str = "https://www.googleapis.com/youtube/v3"
    upload: str = "https://www.googleapis.com/upload/youtube/v3/videos"

    @classmethod
    def stand_in(cls, base: str) -> GoogleEndpoints:
        """A stand-in for Google at ``base``: tests only (refused in other environments)."""
        root = base.rstrip("/")
        return cls(
            authorize=f"{root}/o/oauth2/v2/auth",
            token=f"{root}/token",
            revoke=f"{root}/revoke",
            api=f"{root}/youtube/v3",
            upload=f"{root}/upload/youtube/v3/videos",
        )


@dataclass
class Google:
    """How the command centre reaches Google. Tests swap in a stand-in ``transport`` and
    set ``backoff_scale`` to 0 so retries do not wait."""

    endpoints: GoogleEndpoints = field(default_factory=GoogleEndpoints)
    transport: httpx2.BaseTransport | None = None
    backoff_scale: float = 1.0

    def client(self) -> httpx2.Client:
        return httpx2.Client(
            transport=self.transport,
            timeout=httpx2.Timeout(60.0, connect=15.0),
            follow_redirects=False,
        )


@dataclass(frozen=True)
class OAuthClient:
    """The operator's own Google Cloud OAuth client (type "Desktop app")."""

    client_id: str
    # Google says a desktop app's client secret is not confidential; it is still kept out
    # of logs, responses and reprs.
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class Grant:
    access_token: str = field(repr=False)
    expires_in: int
    refresh_token: str | None = field(default=None, repr=False)
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChannelInfo:
    id: str
    title: str
    custom_url: str = ""


class YouTubeError(Exception):
    """A refusal or failure from Google, in words the operator can act on.

    ``code`` is one of: ``reconnect_needed`` (sign in again), ``quota_exceeded`` (wait for
    the daily reset), ``unavailable`` (Google had a problem; trying again may work),
    ``session_expired``, ``no_channel``, ``refused`` (anything else Google refused).
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "refused",
        retryable: bool = False,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after


# -- sign-in -------------------------------------------------------------------------


def pkce_pair() -> tuple[str, str]:
    """A PKCE code verifier and its S256 challenge (RFC 7636)."""
    verifier = secrets.token_urlsafe(64)  # 86 characters from the allowed alphabet
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(
    endpoints: GoogleEndpoints, client_id: str, redirect_uri: str, state: str, challenge: str
) -> str:
    """Google's consent page. Desktop apps always get a refresh token; ``prompt`` lets the
    operator pick the account (or brand account) every time and makes Google issue a fresh
    refresh token on each connection."""
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account consent",
        }
    )
    return f"{endpoints.authorize}?{query}"


def exchange_code(
    http: httpx2.Client,
    endpoints: GoogleEndpoints,
    client: OAuthClient,
    code: str,
    verifier: str,
    redirect_uri: str,
) -> Grant:
    response = http.post(
        endpoints.token,
        data={
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
    )
    grant = _grant(_json(response, "signing in with Google"))
    if not grant.refresh_token:
        raise YouTubeError(
            "Google did not issue a refresh token; remove the app's access in your Google "
            "account and connect again",
            code="reconnect_needed",
        )
    return grant


def refresh_access(
    http: httpx2.Client, endpoints: GoogleEndpoints, client: OAuthClient, refresh_token: str
) -> Grant:
    response = http.post(
        endpoints.token,
        data={
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )
    return _grant(_json(response, "renewing the YouTube sign-in"))


def revoke(http: httpx2.Client, endpoints: GoogleEndpoints, token: str) -> None:
    """Withdraw the grant at Google, so it leaves the account's third-party access list."""
    response = http.post(endpoints.revoke, data={"token": token})
    _json(response, "withdrawing the YouTube sign-in")


def _grant(body: dict[str, Any]) -> Grant:
    access = body.get("access_token")
    if not isinstance(access, str) or not access:
        raise YouTubeError("Google's answer had no access token", code="refused")
    granted = tuple(str(body.get("scope", "")).split())
    missing = [scope for scope in SCOPES if granted and scope not in granted]
    if missing:
        names = ", ".join(scope.rsplit("/", 1)[-1] for scope in missing)
        raise YouTubeError(
            f"the sign-in did not grant {names}; connect again and allow every permission",
            code="reconnect_needed",
        )
    refresh = body.get("refresh_token")
    return Grant(
        access_token=access,
        expires_in=int(body.get("expires_in") or 3600),
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        scopes=granted,
    )


# -- YouTube Data API ------------------------------------------------------------------


def my_channel(http: httpx2.Client, endpoints: GoogleEndpoints, access_token: str) -> ChannelInfo:
    """The YouTube channel the sign-in belongs to."""
    response = http.get(
        f"{endpoints.api}/channels",
        params={"part": "snippet", "mine": "true"},
        headers=_auth(access_token),
    )
    items = _json(response, "reading your YouTube channel").get("items") or []
    if not items or not isinstance(items[0], dict) or not items[0].get("id"):
        raise YouTubeError(
            "this Google account has no YouTube channel; create one on YouTube, then connect",
            code="no_channel",
        )
    snippet = items[0].get("snippet") or {}
    return ChannelInfo(
        id=str(items[0]["id"]),
        title=str(snippet.get("title", ""))[:200],
        custom_url=str(snippet.get("customUrl", ""))[:200],
    )


def video_state(
    http: httpx2.Client, endpoints: GoogleEndpoints, access_token: str, video_id: str
) -> dict[str, Any]:
    """Where YouTube is with an uploaded video: upload, privacy and processing status."""
    response = http.get(
        f"{endpoints.api}/videos",
        params={"part": "status,processingDetails", "id": video_id},
        headers=_auth(access_token),
    )
    items = _json(response, "checking the video on YouTube").get("items") or []
    if not items:
        return {"uploadStatus": "deleted"}  # deleted, or no longer visible to this account
    return summarise_video(items[0])


def summarise_video(item: dict[str, Any]) -> dict[str, Any]:
    """The few facts about a video worth keeping (from an insert or list answer)."""
    status = item.get("status") or {}
    processing = item.get("processingDetails") or {}
    facts = {
        "uploadStatus": status.get("uploadStatus"),
        "privacyStatus": status.get("privacyStatus"),
        "failureReason": status.get("failureReason"),
        "rejectionReason": status.get("rejectionReason"),
        "processingStatus": processing.get("processingStatus"),
        "channelTitle": (item.get("snippet") or {}).get("channelTitle"),
    }
    return {key: str(value)[:200] for key, value in facts.items() if value}


# -- resumable upload ---------------------------------------------------------------------


def start_upload(
    http: httpx2.Client,
    endpoints: GoogleEndpoints,
    access_token: str,
    resource: dict[str, Any],
    size: int,
    media_type: str,
) -> str:
    """Open an upload session for the video's details; returns the session's address."""
    if resource.get("status", {}).get("privacyStatus") != "private":
        raise ValueError("uploads are always private")  # the rule of ADR-031, held here too
    response = http.post(
        endpoints.upload,
        params={"uploadType": "resumable", "part": "snippet,status"},
        json=resource,
        headers={
            **_auth(access_token),
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": media_type,
        },
    )
    _json(response, "starting the upload")
    location = response.headers.get("location")
    if not location:
        raise YouTubeError("YouTube did not return an upload address", retryable=True)
    return location


def upload_video(
    http: httpx2.Client,
    endpoints: GoogleEndpoints,
    token: Callable[[], str],
    resource: dict[str, Any],
    path: Path,
    media_type: str,
    *,
    on_progress: Callable[[int], None] = lambda _: None,
    chunk_bytes: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Upload ``path`` with ``resource`` as its details; returns YouTube's video resource.

    ``token`` returns a valid access token (renewing it when needed). After a dropped
    connection or a 5xx, the upload waits (exponential backoff), asks the session how much
    it has, and resumes from there. It gives up after ``RESUME_TRIES`` failed tries in all.
    """
    chunk_bytes = chunk_bytes or CHUNK_BYTES
    if chunk_bytes % (256 * 1024):
        raise ValueError("chunk_bytes must be a multiple of 256 KiB")
    size = path.stat().st_size
    session_url = start_upload(http, endpoints, token(), resource, size, media_type)
    tries = 0

    def wait_or_give_up(error: Exception) -> None:
        nonlocal tries
        if isinstance(error, YouTubeError) and not error.retryable:
            raise error
        tries += 1
        if tries > RESUME_TRIES:
            if isinstance(error, YouTubeError):
                raise error
            raise YouTubeError(
                f"the connection to YouTube kept dropping: {type(error).__name__}",
                code="unavailable",
                retryable=True,
            )
        retry_after = error.retry_after if isinstance(error, YouTubeError) else None
        sleep(retry_after or min(60.0, 2.0**tries))

    offset = 0
    while True:
        try:
            return _send_from(
                http, session_url, token, path, size, media_type, offset, chunk_bytes, on_progress
            )
        except (httpx2.TransportError, YouTubeError) as error:
            wait_or_give_up(error)
        # Never assume what arrived: ask the session, and keep asking while it cannot answer.
        while True:
            try:
                state = _upload_state(http, session_url, token(), size)
                break
            except (httpx2.TransportError, YouTubeError) as error:
                wait_or_give_up(error)
        if isinstance(state, dict):
            return state  # everything had arrived before the connection dropped
        offset = state
        on_progress(offset)


def _send_from(
    http: httpx2.Client,
    session_url: str,
    token: Callable[[], str],
    path: Path,
    size: int,
    media_type: str,
    offset: int,
    chunk_bytes: int,
    on_progress: Callable[[int], None],
) -> dict[str, Any]:
    with path.open("rb") as handle:
        while True:
            handle.seek(offset)
            data = handle.read(chunk_bytes)
            if not data:
                raise YouTubeError("YouTube asked for more bytes than the file has")
            last = offset + len(data) - 1
            response = http.put(
                session_url,
                content=data,
                headers={
                    **_auth(token()),
                    "Content-Type": media_type,
                    "Content-Range": f"bytes {offset}-{last}/{size}",
                },
            )
            if response.status_code in (200, 201):
                return _json(response, "uploading the video")
            if response.status_code != 308:
                raise _error(response, "uploading the video")
            offset = _received(response)
            on_progress(offset)


def _upload_state(
    http: httpx2.Client, session_url: str, access_token: str, size: int
) -> int | dict[str, Any]:
    """How many bytes the session has (or the finished video, if it is complete)."""
    response = http.put(
        session_url,
        content=b"",
        headers={**_auth(access_token), "Content-Range": f"bytes */{size}"},
    )
    if response.status_code in (200, 201):
        return _json(response, "uploading the video")
    if response.status_code == 308:
        return _received(response)
    if response.status_code == 404:
        raise YouTubeError(
            "the upload session expired; the upload will start again",
            code="session_expired",
            retryable=False,
            status=404,
        )
    raise _error(response, "resuming the upload")


_RANGE = re.compile(r"^bytes=0-(\d+)$")


def _received(response: httpx2.Response) -> int:
    """The next byte to send, from a 308 answer's ``Range: bytes=0-N`` (none = nothing yet)."""
    header = response.headers.get("range")
    if not header:
        return 0
    match = _RANGE.match(header.strip())
    if not match:
        raise YouTubeError(f"YouTube sent an unexpected Range header: {header[:60]}")
    return int(match.group(1)) + 1


# -- errors ----------------------------------------------------------------------------


def _auth(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


def _json(response: httpx2.Response, what: str) -> dict[str, Any]:
    if not response.is_success:
        raise _error(response, what)
    if not response.content:
        return {}
    try:
        body = response.json()
    except ValueError:
        raise YouTubeError(f"{what}: Google's answer was not JSON", retryable=True) from None
    return body if isinstance(body, dict) else {}


def _error(response: httpx2.Response, what: str) -> YouTubeError:
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = {}
    reason, detail = "", ""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):  # YouTube Data API: {"error": {"errors": [{"reason": ...}]}}
        detail = str(error.get("message") or "")
        errors = error.get("errors") or []
        if errors and isinstance(errors[0], dict):
            reason = str(errors[0].get("reason") or "")
    elif isinstance(error, str):  # OAuth: {"error": "invalid_grant", "error_description": ...}
        reason = error
        detail = str(body.get("error_description") or "")
    retry_after = _retry_after(response.headers.get("retry-after"))
    message = f"{what} failed (HTTP {status}{f', {reason}' if reason else ''})"
    if detail:
        message += f": {_plain(detail)}"
    if reason == "invalid_grant" or status == 401:
        return YouTubeError(
            f"{message}. Connect the channel to YouTube again.",
            code="reconnect_needed",
            status=status,
        )
    if reason in QUOTA_REASONS:
        return YouTubeError(
            f"{message}. The project's daily YouTube quota is used up; it resets at midnight "
            "Pacific Time.",
            code="quota_exceeded",
            status=status,
        )
    if status in RETRY_STATUSES or reason in RATE_REASONS or status == 429:
        return YouTubeError(
            message, code="unavailable", retryable=True, status=status, retry_after=retry_after
        )
    return YouTubeError(message, code="refused", status=status)


def _retry_after(value: str | None) -> float | None:
    if value and value.strip().isdigit():
        return min(300.0, float(value.strip()))
    return None


def _plain(text: str) -> str:
    """Google's message, as one short line of plain text (it may contain HTML)."""
    text = re.sub(r"<[^>]*>", "", text)
    return " ".join(text.split())[:300]
