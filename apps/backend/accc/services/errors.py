"""Errors raised by services. The API turns them into JSON responses with a status code."""

from __future__ import annotations

from typing import Any


class ServiceError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.extra = extra

    def to_detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


class NotFound(ServiceError):
    status_code = 404
    code = "not_found"


class Forbidden(ServiceError):
    status_code = 403
    code = "forbidden"


class Conflict(ServiceError):
    status_code = 409
    code = "conflict"


class LeaseConflict(Conflict):
    """The worker's lease is unknown, expired or no longer valid for this job."""

    code = "lease_conflict"


class Invalid(ServiceError):
    status_code = 422
    code = "invalid"


class PolicyDenied(ServiceError):
    status_code = 422
    code = "policy_denied"


class PayloadTooLarge(ServiceError):
    status_code = 413
    code = "payload_too_large"
