"""Serve the built dashboard (apps/dashboard/dist) from the same origin as the API."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

NOT_BUILT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AI Content Command Centre</title></head>
<body>
<h1>AI Content Command Centre</h1>
<p>The API is running, but the dashboard has not been built yet.</p>
<p>Build it once (needs Node.js 22.12 or newer), from the project folder:</p>
<pre>npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run build</pre>
<p>Then reload this page. To work on the dashboard itself, see the README.</p>
</body></html>"""
# No inline styles: the Content-Security-Policy (style-src 'self') would block them.


def mount_dashboard(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():

        @app.get("/", include_in_schema=False)
        def dashboard_not_built() -> HTMLResponse:
            return HTMLResponse(NOT_BUILT)

        return

    root = dist.resolve()
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="dashboard-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)
        # Client-side routes (e.g. /jobs/123) all load the single-page app.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
