"""Authentication and system status."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from accc.domain.enums import Role
from accc.schemas.common import Out, Schema


class LoginRequest(Schema):
    token: str = Field(min_length=1, max_length=512)


class SessionOut(Out):
    role: Role
    csrf_token: str | None = Field(
        default=None, description="Send as X-ACCC-CSRF on every change made with the session"
    )
    expires_at: datetime | None = None


class HealthOut(Out):
    status: str
    version: str


class ApprovalRuleOut(Out):
    required: bool
    locked: bool


class SystemStatusOut(Out):
    version: str
    environment: str
    server_time: datetime
    started_at: datetime
    database_revision: str | None
    job_counts: dict[str, int]
    pending_approvals: int
    workers_online: int
    providers_enabled: int
    approval_policy: dict[str, ApprovalRuleOut]
    limits: dict[str, Any]
