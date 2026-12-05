"""Pure ASGI middleware: security headers and a request body size limit."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs

Scope = dict[str, Any]
Receive = Any
Send = Any
ASGIApp = Any

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# Asset downloads (user-generated files) get an even stricter policy.
ASSET_CONTENT_SECURITY_POLICY = "default-src 'none'; sandbox"

BASE_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
]

_UPLOAD_PATH = re.compile(r"^/api/(worker/jobs/[^/]+/outputs|library/files)/[^/]+$")


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in BASE_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                if b"content-security-policy" not in present:
                    policy = (
                        ASSET_CONTENT_SECURITY_POLICY
                        if path.startswith(("/api/assets/", "/api/library/"))
                        else CONTENT_SECURITY_POLICY
                    )
                    headers.append((b"content-security-policy", policy.encode("ascii")))
                if path.startswith("/api/") and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimitMiddleware:
    """Reject oversized JSON bodies early. Uploads are limited while streaming instead."""

    def __init__(self, app: ASGIApp, max_bytes: int = 2 * 1024 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _UPLOAD_PATH.match(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    too_large = int(value) > self.max_bytes
                except ValueError:
                    too_large = True
                if too_large:
                    await _reject(
                        send,
                        413,
                        b'{"detail":{"code":"payload_too_large",'
                        b'"message":"request body is too large"}}',
                    )
                    return
        received = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise ValueError("request body is too large")
            return message  # type: ignore[no-any-return]

        await self.app(scope, limited_receive, send)


async def _reject(send: Send, status: int, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


GOOGLE_CALLBACK_PATH = "/api/youtube/callback"


class GoogleRedirectMiddleware:
    """Route Google's sign-in answer to the API (ADR-031).

    Google sends the browser back to ``http://127.0.0.1:<port>``, the loopback form it
    documents for desktop apps, so the answer arrives at ``/`` with ``state`` and ``code``
    (or ``error``) in the query. Only that combination goes to the callback; everything
    else at ``/`` is the dashboard as usual.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == "/" and scope.get("method") == "GET":
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            if "state" in query and ("code" in query or "error" in query):
                path = GOOGLE_CALLBACK_PATH
                scope = {**scope, "path": path, "raw_path": path.encode("ascii")}
        await self.app(scope, receive, send)
