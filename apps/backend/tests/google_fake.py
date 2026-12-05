"""A stand-in for Google's sign-in and the YouTube Data API, for tests (ADR-031).

It answers what the command centre asks - token exchange and refresh, revoke, channels.list,
videos.list and the resumable upload - and checks the requests the way Google would: the
OAuth client, PKCE, the redirect address, bearer tokens and Content-Range. It records every
upload, so tests can check that each one was private and arrived byte for byte.

``Fault`` entries make the next matching request fail once: with an HTTP error, a dropped
connection, or a dropped connection after the request was handled (the bytes arrived but
the answer was lost).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2

from accc.services.youtube import SCOPES

BASE = "https://google.test"
CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-desktop-client-secret"


@dataclass
class Fault:
    route: str  # "METHOD /path" prefix, for example "PUT /upload/session"
    status: int = 503
    reason: str = ""
    drop: bool = False  # the connection drops before an answer
    after: bool = False  # with drop: the request was handled first
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class UploadSession:
    metadata: dict[str, Any]
    size: int
    media_type: str
    received: bytearray = field(default_factory=bytearray)
    video: dict[str, Any] | None = None


class FakeGoogle:
    def __init__(self) -> None:
        self.codes: dict[str, tuple[str, str]] = {}  # code -> (PKCE challenge, redirect address)
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.revoked: list[str] = []
        self.granted_scope = " ".join(SCOPES)
        self.channel: dict[str, Any] | None = {
            "id": "UCtestchannel0000000000a",
            "snippet": {"title": "Ocean Facts", "customUrl": "@oceanfacts"},
        }
        self.sessions: dict[str, UploadSession] = {}
        self.videos: dict[str, dict[str, Any]] = {}
        self.uploads: list[dict[str, Any]] = []
        self.faults: list[Fault] = []
        self.requests: list[str] = []
        self._count = 0

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)

    # -- what the operator does on Google's pages ---------------------------------------
    def consent(self, authorization_url: str) -> dict[str, str]:
        """The operator allows access: returns the query Google sends the browser back with."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(authorization_url).query).items()}
        assert authorization_url.startswith(f"{BASE}/o/oauth2/v2/auth?")
        assert query["client_id"] == CLIENT_ID and query["response_type"] == "code"
        assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
        assert set(query["scope"].split()) == set(SCOPES)
        code = f"code-{secrets.token_hex(8)}"
        self.codes[code] = (query["code_challenge"], query["redirect_uri"])
        return {"state": query["state"], "code": code, "scope": query["scope"]}

    def process(self, video_id: str, outcome: str = "processed") -> None:
        """YouTube finishes processing a video."""
        video = self.videos[video_id]
        video["status"]["uploadStatus"] = outcome
        video["processingDetails"]["processingStatus"] = (
            "succeeded" if outcome == "processed" else "failed"
        )

    def fail(self, route: str, times: int = 1, **fault: Any) -> None:
        self.faults.extend(Fault(route, **fault) for _ in range(times))

    # -- requests ---------------------------------------------------------------------------
    def handle(self, request: httpx2.Request) -> httpx2.Response:
        key = f"{request.method} {request.url.path}"
        self.requests.append(key)
        for fault in self.faults:
            if key.startswith(fault.route):
                self.faults.remove(fault)
                if fault.drop and fault.after:
                    self._route(request)
                if fault.drop:
                    raise httpx2.ConnectError("connection dropped", request=request)
                return httpx2.Response(
                    fault.status, json=_error(fault.status, fault.reason), headers=fault.headers
                )
        return self._route(request)

    def _route(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/token":
            return self._token(request)
        if path == "/revoke":
            token = _form(request).get("token", "")
            self.revoked.append(token)
            self.refresh_tokens.discard(token)
            return httpx2.Response(200)
        if not self._authorised(request):
            return httpx2.Response(401, json=_error(401, "authError"))
        if path == "/youtube/v3/channels":
            assert request.url.params.get("mine") == "true"
            return httpx2.Response(200, json={"items": [self.channel] if self.channel else []})
        if path == "/youtube/v3/videos":
            video = self.videos.get(request.url.params.get("id", ""))
            return httpx2.Response(200, json={"items": [video] if video else []})
        if path == "/upload/youtube/v3/videos" and request.method == "POST":
            return self._start(request)
        if path.startswith("/upload/session/") and request.method == "PUT":
            return self._put(request)
        return httpx2.Response(404, json=_error(404, "notFound"))

    def _authorised(self, request: httpx2.Request) -> bool:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        return scheme == "Bearer" and token in self.access_tokens

    def _token(self, request: httpx2.Request) -> httpx2.Response:
        form = _form(request)
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return httpx2.Response(401, json={"error": "invalid_client"})
        access = f"access-{secrets.token_hex(8)}"
        if form.get("grant_type") == "authorization_code":
            challenge, redirect = self.codes.pop(form.get("code", ""), ("", ""))
            verifier = form.get("code_verifier", "")
            if not challenge or _challenge(verifier) != challenge:
                return httpx2.Response(400, json=_error(400, "invalid_grant"))
            if form.get("redirect_uri") != redirect:
                return httpx2.Response(400, json=_error(400, "redirect_uri_mismatch"))
            refresh = f"refresh-{secrets.token_hex(8)}"
            self.refresh_tokens.add(refresh)
            self.access_tokens.add(access)
            body = {"access_token": access, "expires_in": 3599, "refresh_token": refresh}
            return httpx2.Response(200, json={**body, "scope": self.granted_scope})
        if form.get("grant_type") == "refresh_token":
            if form.get("refresh_token") not in self.refresh_tokens:
                return httpx2.Response(400, json=_error(400, "invalid_grant"))
            self.access_tokens.add(access)
            body = {"access_token": access, "expires_in": 3599, "scope": self.granted_scope}
            return httpx2.Response(200, json=body)
        return httpx2.Response(400, json={"error": "unsupported_grant_type"})

    def _start(self, request: httpx2.Request) -> httpx2.Response:
        params = request.url.params
        assert params.get("uploadType") == "resumable" and params.get("part") == "snippet,status"
        metadata = json.loads(request.content)
        self._count += 1
        session_id = f"s{self._count}"
        self.sessions[session_id] = UploadSession(
            metadata=metadata,
            size=int(request.headers["x-upload-content-length"]),
            media_type=request.headers["x-upload-content-type"],
        )
        return httpx2.Response(200, headers={"Location": f"{BASE}/upload/session/{session_id}"})

    def _put(self, request: httpx2.Request) -> httpx2.Response:
        session = self.sessions.get(request.url.path.rsplit("/", 1)[-1])
        if session is None:
            return httpx2.Response(404, json=_error(404, "notFound"))
        content_range = request.headers.get("content-range", "")
        if content_range != f"bytes */{session.size}":
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", content_range)
            assert match, content_range
            first, last, total = (int(g) for g in match.groups())
            assert total == session.size and request.headers["content-type"] == session.media_type
            assert len(request.content) == last - first + 1
            if first != len(session.received):
                return httpx2.Response(400, json=_error(400, "badContentRange"))
            session.received.extend(request.content)
        if len(session.received) < session.size:
            done = len(session.received)
            return httpx2.Response(308, headers={"Range": f"bytes=0-{done - 1}"} if done else {})
        if session.video is None:
            session.video = self._finish(session)
        return httpx2.Response(200, json=session.video)

    def _finish(self, session: UploadSession) -> dict[str, Any]:
        assert self.channel is not None
        video_id = f"vid{len(self.videos) + 1:08d}"
        snippet = session.metadata.get("snippet", {})
        status = session.metadata.get("status", {})
        video = {
            "kind": "youtube#video",
            "id": video_id,
            "snippet": {
                **snippet,
                "channelId": self.channel["id"],
                "channelTitle": self.channel["snippet"]["title"],
            },
            "status": {
                "uploadStatus": "uploaded",
                "privacyStatus": status.get("privacyStatus", "public"),  # Google's default
                "selfDeclaredMadeForKids": status.get("selfDeclaredMadeForKids"),
                "containsSyntheticMedia": status.get("containsSyntheticMedia"),
            },
            "processingDetails": {"processingStatus": "processing"},
        }
        self.videos[video_id] = video
        self.uploads.append(
            {"metadata": session.metadata, "content": bytes(session.received), "id": video_id}
        )
        return {key: value for key, value in video.items() if key != "processingDetails"}


def _form(request: httpx2.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode("ascii")).items()}


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _error(status: int, reason: str) -> dict[str, Any]:
    if reason in ("invalid_grant", "redirect_uri_mismatch", "invalid_client"):
        return {"error": reason, "error_description": "Token has been expired or revoked."}
    return {
        "error": {
            "code": status,
            "message": f"<b>{reason or 'backendError'}</b> from the stand-in",
            "errors": [{"reason": reason or "backendError", "domain": "youtube"}],
        }
    }
