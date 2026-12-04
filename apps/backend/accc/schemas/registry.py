"""Providers, models, workflows and workers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import Field

from accc.domain.enums import (
    CommercialUse,
    CostClass,
    Execution,
    IntegrationStatus,
    ProviderKind,
    TransportKind,
    WorkflowStatus,
)
from accc.schemas.common import Out, Schema
from accc.schemas.core import PolicyReasonOut


class ProviderUpdate(Schema):
    enabled: bool
    note: str = Field(default="", max_length=500, description="Why (kept in the audit log)")


class ProviderPolicyOut(Out):
    can_enable: bool
    needs_approval: bool
    reasons: list[PolicyReasonOut]


class ProviderOut(Out):
    id: str
    name: str
    kind: ProviderKind
    execution: Execution
    transport: TransportKind
    cost_class: CostClass
    integration_status: IntegrationStatus
    enabled: bool
    capabilities: list[str]
    source: str
    terms_url: str
    verified_on: date | None
    quota_notes: str
    notes: str
    in_config: bool
    updated_at: datetime
    policy: ProviderPolicyOut
    pending_approval_id: str | None = None


class ProviderUpdateResult(Out):
    provider: ProviderOut
    approval_id: str | None = Field(
        default=None, description="Set when enabling needs an approval (trial providers)"
    )


class ModelOut(Out):
    id: str
    name: str
    capability: str
    code_licence: str
    weights_licence: str
    commercial_use: CommercialUse
    licence_url: str
    source_url: str
    verified_on: date | None
    notes: str
    in_config: bool


class OutputRuleOut(Out):
    role: str
    media_types: list[str]
    min_count: int
    max_count: int


class InputRuleOut(OutputRuleOut):
    """Which approved files a job may take as input, for one role."""


class WorkflowOut(Out):
    id: str
    key: str
    version: int
    name: str
    description: str
    engine: str
    capability: str
    model_id: str | None
    providers: list[str]
    parameters_schema: dict[str, Any]
    inputs: list[InputRuleOut]
    outputs: list[OutputRuleOut]
    limits: dict[str, Any]
    checksum: str
    source_path: str
    status: WorkflowStatus
    created_at: datetime


class WorkerOut(Out):
    id: str
    providers: list[str]
    engines: list[str]
    protocol: str
    first_seen_at: datetime
    last_seen_at: datetime
    current_job_id: str | None
    online: bool
