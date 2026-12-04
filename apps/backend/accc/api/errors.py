"""Turn service errors into JSON responses: ``{"detail": {"code": ..., "message": ...}}``."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from accc.domain.job_states import InvalidTransition
from accc.registry import RegistryError
from accc.services.errors import ServiceError

log = logging.getLogger("accc.api")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def _service_error(_: Request, error: ServiceError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None
        return JSONResponse(
            status_code=error.status_code, content={"detail": error.to_detail()}, headers=headers
        )

    @app.exception_handler(InvalidTransition)
    async def _invalid_transition(_: Request, error: InvalidTransition) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": {"code": "invalid_transition", "message": str(error)}},
        )

    @app.exception_handler(RegistryError)
    async def _registry_error(_: Request, error: RegistryError) -> JSONResponse:
        log.error("registry error: %s", error)
        return JSONResponse(
            status_code=500, content={"detail": {"code": "registry_error", "message": str(error)}}
        )
