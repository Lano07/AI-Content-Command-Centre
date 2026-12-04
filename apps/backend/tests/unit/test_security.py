"""Role tokens, signed session cookies and CSRF checks."""

from __future__ import annotations

from collections.abc import Callable

from accc.config import Settings
from accc.domain.enums import Role
from accc.security import (
    Principal,
    _b64,
    csrf_ok,
    generate_secret,
    identify_token,
    issue_session,
    verify_session,
)


def test_each_token_maps_to_its_role(settings: Settings, tokens: dict[str, str]) -> None:
    for role in ("operator", "agent", "worker"):
        assert identify_token(tokens[role], settings) == Role(role)


def test_wrong_tokens_match_nothing(settings: Settings, tokens: dict[str, str]) -> None:
    for value in ("", "nope", tokens["operator"] + "x", tokens["operator"][:-1]):
        assert identify_token(value, settings) is None


def test_unset_tokens_never_match(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(worker_token=None)
    assert identify_token("", settings) is None


def test_session_round_trip(settings: Settings) -> None:
    token = issue_session(settings)
    principal = verify_session(token.value, settings)
    assert principal is not None
    assert principal.role == Role.OPERATOR
    assert principal.via == "session"
    assert principal.csrf_token == token.csrf_token
    assert principal.expires_at is not None
    assert abs((principal.expires_at - token.expires_at).total_seconds()) < 1


def test_forged_or_foreign_sessions_are_rejected(
    settings: Settings, make_settings: Callable[..., Settings]
) -> None:
    token = issue_session(settings)
    payload, signature = token.value.split(".")
    forged_payload = _b64(b'{"r":"operator","exp":4102444800,"c":"x"}')
    assert verify_session(f"{forged_payload}.{signature}", settings) is None
    assert verify_session(token.value + "x", settings) is None
    assert verify_session("garbage", settings) is None
    assert verify_session("a.b.c", settings) is None
    other = make_settings(secret_key="another-secret-key-0123456789abcdefghijk")
    assert verify_session(token.value, other) is None
    assert verify_session(f"{payload}.{signature}", settings) is not None


def test_sessions_expire(settings: Settings, clock) -> None:  # type: ignore[no-untyped-def]
    token = issue_session(settings)
    clock.advance(settings.session_hours * 3600 - 60)
    assert verify_session(token.value, settings) is not None
    clock.advance(120)
    assert verify_session(token.value, settings) is None


def test_only_operator_sessions_are_accepted(settings: Settings) -> None:
    assert verify_session(issue_session(settings, Role.AGENT).value, settings) is None


def test_csrf_is_required_for_sessions_only(settings: Settings) -> None:
    principal = verify_session(issue_session(settings).value, settings)
    assert principal is not None
    assert not csrf_ok(principal, None)
    assert not csrf_ok(principal, "wrong")
    assert csrf_ok(principal, principal.csrf_token)
    assert csrf_ok(Principal(role=Role.AGENT, via="bearer"), None)


def test_generated_secrets_are_long_and_random() -> None:
    first, second = generate_secret(), generate_secret()
    assert len(first) >= 43
    assert first != second
