"""Serving the built dashboard from the API's origin (and the page shown before it is built)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """A stand-in for apps/dashboard/dist, as `vite build` lays it out."""
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>dashboard</title>", encoding="utf-8")
    (root / "assets" / "index-abc123.js").write_text("console.log('hi')", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the dashboard", encoding="utf-8")
    return root


def test_not_built_page_explains_the_build(app_client: TestClient) -> None:
    response = app_client.get("/")
    assert response.status_code == 200
    assert "npm --prefix apps/dashboard ci" in response.text
    assert "npm --prefix apps/dashboard run build" in response.text
    # Our own CSP (style-src 'self') would block inline styles, so the page has none.
    assert "style=" not in response.text
    assert "style-src 'self'" in response.headers["content-security-policy"]


def test_built_dashboard_is_served_with_client_side_routes(start_app, dist: Path) -> None:  # type: ignore[no-untyped-def]
    client = start_app(dashboard_dist=dist)
    index = client.get("/")
    assert index.status_code == 200
    assert "<title>dashboard</title>" in index.text
    assert index.headers["cache-control"] == "no-cache"
    assert "script-src 'self'" in index.headers["content-security-policy"]

    # Deep links (reloading /jobs/... in the browser) load the same single-page app.
    deep = client.get("/jobs/job_123")
    assert deep.status_code == 200
    assert deep.text == index.text

    script = client.get("/assets/index-abc123.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert client.get("/favicon.svg").headers["content-type"].startswith("image/svg+xml")


def test_dashboard_never_hides_api_errors_or_leaves_its_folder(start_app, dist: Path) -> None:  # type: ignore[no-untyped-def]
    client = start_app(dashboard_dist=dist)
    missing = client.get("/api/no-such-endpoint")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/json")
    assert client.get("/api").status_code == 404
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        response = client.get(path)
        assert "outside the dashboard" not in response.text, path
