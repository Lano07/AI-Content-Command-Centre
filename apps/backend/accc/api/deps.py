"""Request dependencies: the runtime, and who is calling (with role checks)."""

from __future__ import annotations

import time
from collections.abc import Callable

from fastapi import Request

from accc.domain.actors import Actor
from accc.domain.enums import Role
from accc.security import (
    CSRF_HEADER,
    SAFE_METHODS,
    SESSION_COOKIE,
    Principal,
    csrf_ok,
    identify_token,
    verify_session,
)
from accc.services.errors import Forbidden, ServiceError
from accc.services.runtime import Runtime


class Unauthorized(ServiceError):
    status_code = 401
    code = "unauthorized"


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime  # type: ignore[no-any-return]


def authenticate(request: Request) -> Principal:
    runtime = get_runtime(request)
    header = request.headers.get("authorization")
    if header:
        scheme, _, token = header.partition(" ")
        role = (
            identify_token(token.strip(), runtime.settings) if scheme.lower() == "bearer" else None
        )
        if role is None:
            time.sleep(0.2)  # slow down guessing; tokens are 256-bit anyway
            raise Unauthorized("invalid token")
        return Principal(role=role, via="bearer")
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        principal = verify_session(cookie, runtime.settings)
        if principal is None:
            raise Unauthorized("your session has expired; sign in again", code="session_expired")
        if request.method not in SAFE_METHODS and not csrf_ok(
            principal, request.headers.get(CSRF_HEADER)
        ):
            raise Forbidden("missing or invalid CSRF token", code="csrf")
        return principal
    raise Unauthorized("sign in or send a bearer token")


def require(*roles: Role) -> Callable[[Request], Principal]:
    allowed = frozenset(roles)

    def dependency(request: Request) -> Principal:
        principal = authenticate(request)
        if principal.role not in allowed:
            names = ", ".join(sorted(r.value for r in allowed))
            raise Forbidden(f"this needs one of these roles: {names}", code="wrong_role")
        return principal

    return dependency


def actor_of(principal: Principal) -> Actor:
    return Actor(principal.role)


OPERATOR_ONLY = require(Role.OPERATOR)
STAFF = require(Role.OPERATOR, Role.AGENT)  # operator or agent
WORKER_ONLY = require(Role.WORKER)
