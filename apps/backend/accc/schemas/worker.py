"""Worker protocol ``accc.job/1`` (HTTP pull).

Authoritative definition of the messages exchanged with workers. The worker
runtime (``accc_worker``) parses the same JSON with the standard library; a
contract test checks they agree.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from accc.schemas.common import Out, Schema, limit_json_size

WORKER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"


class ClaimRequest(Schema):
    worker_id: str = Field(pattern=WORKER_ID_PATTERN)
    providers: list[str] = Field(min_length=1, max_length=20)
    engines: list[str] = Field(min_length=1, max_length=20)
    protocol: str = Field(max_length=32)


class LeaseOut(Out):
    token: str
    expires_at: str
    heartbeat_interval_seconds: float


class WorkflowRefOut(Out):
    id: str
    key: str
    version: int
    engine: str
    checksum: str
    engine_config: dict[str, Any]


class ManifestOutputRule(Out):
    role: str
    media_types: list[str]
    min_count: int
    max_count: int


class LimitsOut(Out):
    max_runtime_seconds: float
    max_output_bytes: int


class ManifestInput(Out):
    """An input file the worker downloads before running the job."""

    role: str
    asset_id: str
    filename: str
    media_type: str
    size: int
    sha256: str


class JobManifestOut(Out):
    protocol: str
    job_id: str
    attempt: int
    provider_id: str
    capability: str
    lease: LeaseOut
    workflow: WorkflowRefOut
    parameters: dict[str, Any]
    inputs: list[ManifestInput]
    outputs: list[ManifestOutputRule]
    limits: LimitsOut


class HeartbeatRequest(Schema):
    phase: Literal["running", "uploading"]
    progress: float = Field(ge=0.0, le=1.0)
    message: str = Field(default="", max_length=200)


class HeartbeatResponse(Out):
    lease_expires_at: str
    cancel_requested: bool


class UploadResponse(Out):
    filename: str
    size: int
    sha256: str


class CompletedOutput(Schema):
    filename: str = Field(max_length=128)
    role: str = Field(max_length=64)
    media_type: str = Field(max_length=64)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _metadata_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        return limit_json_size(value, limit=16_000)


class CompleteRequest(Schema):
    outputs: list[CompletedOutput] = Field(min_length=1, max_length=100)
    metrics: dict[str, Any] = Field(default_factory=dict)
    log_tail: str = Field(default="", max_length=50_000)

    @field_validator("metrics")
    @classmethod
    def _metrics_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        return limit_json_size(value, limit=16_000)


class JobErrorIn(Schema):
    code: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    message: str = Field(max_length=2000)


class FailRequest(Schema):
    error: JobErrorIn
    retryable: bool = False
    log_tail: str = Field(default="", max_length=50_000)


class WorkerAck(Out):
    job_id: str
    status: str
    duplicate: bool = False
    assets: list[str] = Field(default_factory=list)
    approval_id: str | None = None
