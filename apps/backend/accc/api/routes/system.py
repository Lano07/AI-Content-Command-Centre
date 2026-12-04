from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request, Response

from accc import __version__
from accc.api.deps import STAFF, Unauthorized, authenticate, get_runtime
from accc.domain.enums import Role
from accc.schemas.system import HealthOut, LoginRequest, SessionOut, SystemStatusOut
from accc.security import SESSION_COOKIE, Principal, identify_token, issue_session
from accc.services import audit
from accc.services.status import system_status

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    """Liveness check (no sign-in needed)."""
    return HealthOut(status="ok", version=__version__)


@router.get("/system/status", response_model=SystemStatusOut)
def status(request: Request, _: Principal = Depends(STAFF)) -> SystemStatusOut:
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        return system_status(session, runtime)


@router.post("/auth/login", response_model=SessionOut)
def login(body: LoginRequest, request: Request, response: Response) -> SessionOut:
    """Exchange the operator token for a dashboard session cookie."""
    runtime = get_runtime(request)
    if identify_token(body.token, runtime.settings) != Role.OPERATOR:
        time.sleep(0.5)
        raise Unauthorized("that is not the operator token", code="invalid_login")
    session_token = issue_session(runtime.settings)
    response.set_cookie(
        SESSION_COOKIE,
        session_token.value,
        max_age=runtime.settings.session_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
    with runtime.db.write() as session:
        audit.record(
            session,
            "operator",
            "auth.signed_in",
            "session",
            "dashboard",
            {"expires_at": session_token.expires_at.isoformat()},
        )
    return SessionOut(
        role=Role.OPERATOR, csrf_token=session_token.csrf_token, expires_at=session_token.expires_at
    )


@router.post("/auth/logout", status_code=204)
def logout(response: Response) -> Response:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    response.status_code = 204
    return response


@router.get("/auth/me", response_model=SessionOut)
def me(request: Request) -> SessionOut:
    """Who am I? For the dashboard this also returns the CSRF token after a page reload."""
    principal = authenticate(request)
    return SessionOut(
        role=principal.role, csrf_token=principal.csrf_token, expires_at=principal.expires_at
    )
