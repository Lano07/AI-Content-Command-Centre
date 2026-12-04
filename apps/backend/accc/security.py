"""Authentication: bearer tokens per role, and a signed session cookie for the dashboard.

Roles
- operator: you. Signs in to the dashboard with the operator token; the browser
  then holds a signed, HttpOnly, SameSite=Strict session cookie. Changes made
  with the cookie must also send the CSRF token (header ``X-ACCC-CSRF``).
- agent: Claude Code, through the ``accc`` CLI (``Authorization: Bearer``).
- worker: compute workers, only for the ``/api/worker`` endpoints.

Tokens are compared in constant time and never logged.

What this protects against: mistakes, other websites in your browser (CSRF,
DNS rebinding), and other devices on the network. It does not protect against a
program running as your own Windows user, which can read the data folder and
``.env`` directly; Claude Code is kept away from those by its permission settings
(see ``.claude/settings.json``) and CLAUDE.md.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from accc import timeutil
from accc.config import Settings
from accc.domain.enums import Role

SESSION_COOKIE = "accc_session"
CSRF_HEADER = "X-ACCC-CSRF"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class Principal:
    role: Role
    via: Literal["bearer", "session"]
    csrf_token: str | None = None
    expires_at: datetime | None = None


def identify_token(token: str, settings: Settings) -> Role | None:
    """Which role does this bearer token belong to? Constant-time comparison."""
    if not token:
        return None
    candidate = token.encode("utf-8")
    match: Role | None = None
    for role, secret in (
        (Role.OPERATOR, settings.operator_token),
        (Role.AGENT, settings.agent_token),
        (Role.WORKER, settings.worker_token),
    ):
        if secret is None:
            continue
        expected = secret.get_secret_value().encode("utf-8")
        # Compare against every token (no early exit) so timing reveals nothing.
        if expected and hmac.compare_digest(candidate, expected):
            match = role
    return match


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signature(secret: str, payload: str) -> str:
    key = hashlib.sha256(b"accc-session:" + secret.encode("utf-8")).digest()
    return _b64(hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest())


@dataclass(frozen=True)
class SessionToken:
    value: str
    csrf_token: str
    expires_at: datetime


def issue_session(settings: Settings, role: Role = Role.OPERATOR) -> SessionToken:
    if settings.secret_key is None:
        raise RuntimeError("ACCC_SECRET_KEY is not configured")
    expires_at = timeutil.utcnow() + timedelta(hours=settings.session_hours)
    csrf_token = secrets.token_urlsafe(24)
    payload = _b64(
        json.dumps(
            {"r": str(role), "exp": int(expires_at.timestamp()), "c": csrf_token},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    value = f"{payload}.{_signature(settings.secret_key.get_secret_value(), payload)}"
    return SessionToken(value=value, csrf_token=csrf_token, expires_at=expires_at)


def verify_session(value: str, settings: Settings) -> Principal | None:
    """Return the session's principal, or ``None`` if it is forged, malformed or expired."""
    if settings.secret_key is None or value.count(".") != 1:
        return None
    payload, signature = value.split(".")
    expected = _signature(settings.secret_key.get_secret_value(), payload)
    if not hmac.compare_digest(signature.encode("ascii", "replace"), expected.encode("ascii")):
        return None
    try:
        data = json.loads(_unb64(payload))
        role = Role(data["r"])
        expires_at = datetime.fromtimestamp(int(data["exp"]), tz=UTC)
        csrf_token = str(data["c"])
    except (ValueError, KeyError, TypeError):
        return None
    if role != Role.OPERATOR or expires_at <= timeutil.utcnow():
        return None
    return Principal(role=role, via="session", csrf_token=csrf_token, expires_at=expires_at)


def csrf_ok(principal: Principal, header_value: str | None) -> bool:
    if principal.via != "session":
        return True
    if not header_value or not principal.csrf_token:
        return False
    return hmac.compare_digest(header_value.encode("utf-8"), principal.csrf_token.encode("utf-8"))


def generate_secret() -> str:
    """A new random secret for ``.env`` (43 URL-safe characters, 256 bits)."""
    return secrets.token_urlsafe(32)
