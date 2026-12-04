"""Who may call what, the dashboard session (cookie + CSRF), and the HTTP hardening."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from accc.security import CSRF_HEADER, SESSION_COOKIE


def code_of(response: Any) -> str:
    return response.json()["detail"]["code"]  # type: ignore[no-any-return]


# -- tokens and roles -----------------------------------------------------------------------------


def test_health_needs_no_sign_in(app_client: TestClient) -> None:
    response = app_client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_everything_else_needs_a_token(app_client: TestClient) -> None:
    for path in ("/api/system/status", "/api/channels", "/api/jobs", "/api/providers"):
        response = app_client.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
    response = app_client.get("/api/jobs", headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401
    assert code_of(response) == "unauthorized"
    basic = app_client.get("/api/jobs", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert basic.status_code == 401


def test_workers_only_reach_worker_endpoints(worker) -> None:  # type: ignore[no-untyped-def]
    for path in ("/api/jobs", "/api/system/status", "/api/approvals", "/api/assets"):
        response = worker.get(path)
        assert response.status_code == 403, path
        assert code_of(response) == "wrong_role"


def test_the_agent_cannot_approve_or_change_policy(flow) -> None:  # type: ignore[no-untyped-def]
    job = flow.job()
    agent = flow.agent
    decision = {"decision": "approve", "note": "looks fine to me"}
    response = agent.post(f"/api/approvals/{job['approval_id']}/decision", json=decision)
    assert response.status_code == 403
    assert agent.post("/api/channels", json={"name": "Mine"}).status_code == 403
    channel_id = flow.agent.get("/api/projects").json()[0]["channel_id"]
    patch = agent.patch(f"/api/channels/{channel_id}", json={"monetised": True})
    assert patch.status_code == 403
    assert agent.patch("/api/providers/mock", json={"enabled": False}).status_code == 403
    assert flow.get_job(job["id"])["status"] == "awaiting_approval"
    approval = flow.operator.get(f"/api/approvals/{job['approval_id']}").json()
    assert approval["status"] == "pending"


def test_status_overview(operator, flow) -> None:  # type: ignore[no-untyped-def]
    flow.job()
    status = operator.get("/api/system/status").json()
    assert status["environment"] == "test"
    assert status["database_revision"] is not None
    assert status["pending_approvals"] == 1
    assert status["job_counts"]["awaiting_approval"] == 1
    assert status["providers_enabled"] == 1  # only the mock provider
    assert status["approval_policy"]["run_generation"] == {"required": True, "locked": False}
    assert status["approval_policy"]["publish_public"] == {"required": True, "locked": True}


# -- dashboard session ----------------------------------------------------------------------------


def login(client: TestClient, token: str) -> dict[str, Any]:
    response = client.post("/api/auth/login", json={"token": token})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_login_sets_a_strict_http_only_cookie(app_client: TestClient, tokens) -> None:  # type: ignore[no-untyped-def]
    response = app_client.post("/api/auth/login", json={"token": tokens["operator"]})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/" in cookie
    body = response.json()
    assert body["role"] == "operator"
    assert body["csrf_token"]


def test_only_the_operator_token_signs_in(app_client: TestClient, tokens) -> None:  # type: ignore[no-untyped-def]
    for token in (tokens["agent"], tokens["worker"], "guess"):
        response = app_client.post("/api/auth/login", json={"token": token})
        assert response.status_code == 401
        assert code_of(response) == "invalid_login"
        assert "set-cookie" not in response.headers


def test_session_changes_need_the_csrf_token(app_client: TestClient, tokens) -> None:  # type: ignore[no-untyped-def]
    session = login(app_client, tokens["operator"])
    assert app_client.get("/api/channels").status_code == 200  # reads need no CSRF token

    response = app_client.post("/api/channels", json={"name": "Cooking"})
    assert response.status_code == 403
    assert code_of(response) == "csrf"
    wrong = app_client.post(
        "/api/channels", json={"name": "Cooking"}, headers={CSRF_HEADER: "wrong"}
    )
    assert wrong.status_code == 403
    right = app_client.post(
        "/api/channels", json={"name": "Cooking"}, headers={CSRF_HEADER: session["csrf_token"]}
    )
    assert right.status_code == 201

    me = app_client.get("/api/auth/me").json()
    assert me["role"] == "operator"
    assert me["csrf_token"] == session["csrf_token"]


def test_sessions_expire(app_client: TestClient, tokens, clock, settings) -> None:  # type: ignore[no-untyped-def]
    login(app_client, tokens["operator"])
    clock.advance(settings.session_hours * 3600 + 1)
    response = app_client.get("/api/channels")
    assert response.status_code == 401
    assert code_of(response) == "session_expired"


def test_tampered_cookie_is_refused(app_client: TestClient, tokens) -> None:  # type: ignore[no-untyped-def]
    login(app_client, tokens["operator"])
    value = app_client.cookies.get(SESSION_COOKIE)
    app_client.cookies.clear()
    app_client.cookies.set(SESSION_COOKIE, value[:-2] + "xx")
    assert app_client.get("/api/channels").status_code == 401
    app_client.cookies.clear()
    app_client.cookies.set(SESSION_COOKIE, value)
    assert app_client.get("/api/channels").status_code == 200


def test_logout_clears_the_cookie(app_client: TestClient, tokens) -> None:  # type: ignore[no-untyped-def]
    login(app_client, tokens["operator"])
    response = app_client.post("/api/auth/logout")
    assert response.status_code == 204
    assert f'{SESSION_COOKIE}=""' in response.headers["set-cookie"]
    assert app_client.get("/api/channels").status_code == 401


def test_sign_in_is_audited(app_client: TestClient, tokens, operator) -> None:  # type: ignore[no-untyped-def]
    login(app_client, tokens["operator"])
    actions = [e["action"] for e in operator.get("/api/audit").json()]
    assert "auth.signed_in" in actions


# -- HTTP hardening -------------------------------------------------------------------------------


def test_unknown_host_headers_are_refused(app_client: TestClient) -> None:
    # Defends against DNS rebinding: a web page cannot reach the API through another name.
    response = app_client.get("/api/health", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert app_client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200


def test_security_headers(app_client: TestClient) -> None:
    headers = app_client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in headers  # no CORS


def test_no_cors_preflight(app_client: TestClient) -> None:
    response = app_client.options(
        "/api/jobs",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in response.headers


def test_large_bodies_are_refused(operator) -> None:  # type: ignore[no-untyped-def]
    big = {"name": "Big", "description": "x" * (3 * 1024 * 1024)}
    response = operator.post("/api/channels", json=big)
    assert response.status_code == 413
    assert code_of(response) == "payload_too_large"


def test_unknown_fields_are_refused(operator) -> None:  # type: ignore[no-untyped-def]
    response = operator.post("/api/channels", json={"name": "Cooking", "is_admin": True})
    assert response.status_code == 422


def test_api_schema_is_published_but_docs_ui_is_off(app_client: TestClient) -> None:
    schema = app_client.get("/api/openapi.json")
    assert schema.status_code == 200
    assert "/api/worker/claim" in schema.json()["paths"]
    assert app_client.get("/docs").status_code == 404
    assert app_client.get("/redoc").status_code == 404


def test_unknown_api_paths_are_404(operator) -> None:  # type: ignore[no-untyped-def]
    assert operator.get("/api/nothing-here").status_code == 404
    assert operator.get("/api/jobs/job_missing").status_code == 404
