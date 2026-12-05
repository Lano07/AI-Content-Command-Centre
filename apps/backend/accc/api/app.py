"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from accc import __version__
from accc.api.errors import install_error_handlers
from accc.api.middleware import (
    BodySizeLimitMiddleware,
    GoogleRedirectMiddleware,
    SecurityHeadersMiddleware,
)
from accc.api.routes import (
    approvals,
    assets,
    audit,
    channels,
    characters,
    jobs,
    library,
    pipeline,
    projects,
    publishing,
    registry,
    studio,
    system,
)
from accc.api.routes import worker as worker_routes
from accc.api.static import mount_dashboard
from accc.config import Settings, get_settings
from accc.services import uploads, worker
from accc.services.bootstrap import build_runtime
from accc.services.runtime import Runtime

log = logging.getLogger("accc")


def run_maintenance(runtime: Runtime) -> int:
    """Expire stale leases and clear upload leftovers. Returns how many jobs were re-queued."""
    with runtime.db.write() as session:
        reaped = worker.reap_expired_leases(session, runtime)
        worker.sweep_staging(session, runtime)
    if reaped:
        log.info("re-queued or failed %d job(s) whose worker stopped responding", reaped)
    return reaped


async def _maintenance_loop(runtime: Runtime) -> None:
    while True:
        await asyncio.sleep(runtime.settings.lease_sweep_seconds)
        try:
            await asyncio.to_thread(run_maintenance, runtime)
        except Exception:
            log.exception("maintenance run failed")


def run_uploads(runtime: Runtime) -> bool:
    """Start the next due YouTube upload and follow recent ones. Returns whether one ran."""
    ran = uploads.run_due(runtime)
    uploads.follow_due(runtime)
    return ran


async def _upload_loop(runtime: Runtime) -> None:
    while True:
        await asyncio.sleep(runtime.settings.upload_poll_seconds)
        try:
            while await asyncio.to_thread(run_uploads, runtime):
                pass  # another upload may be due straight away
        except Exception:
            log.exception("upload run failed")


def create_app(settings: Settings | None = None, *, runtime: Runtime | None = None) -> FastAPI:
    settings = settings or (runtime.settings if runtime else get_settings())

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active = runtime or build_runtime(settings)
        app.state.runtime = active
        requeued = await asyncio.to_thread(uploads.recover_interrupted, active)
        if requeued:
            log.info(
                "%d YouTube upload(s) were cut off by the last stop; they start again", requeued
            )
        tasks = [
            asyncio.create_task(_maintenance_loop(active)),
            asyncio.create_task(_upload_loop(active)),
        ]
        try:
            yield
        finally:
            active.stopping.set()  # a running upload stops between chunks and is re-queued
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if runtime is None:
                active.close()

    app = FastAPI(
        title="AI Content Command Centre",
        version=__version__,
        description="Local control plane: channels, projects, jobs, approvals and workers.",
        lifespan=lifespan,
        docs_url=None,  # Swagger UI loads scripts from a CDN; the schema is enough
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    install_error_handlers(app)
    for module in (
        system,
        channels,
        projects,
        jobs,
        approvals,
        assets,
        registry,
        audit,
        worker_routes,
        studio,
        pipeline,
        library,
        publishing,
        characters,
    ):
        app.include_router(module.router, prefix="/api")
    mount_dashboard(app, settings.dashboard_path)

    # Added innermost first: requests pass
    # SecurityHeaders -> TrustedHost -> BodySizeLimit -> GoogleRedirect.
    app.add_middleware(GoogleRedirectMiddleware)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(SecurityHeadersMiddleware)
    return app
