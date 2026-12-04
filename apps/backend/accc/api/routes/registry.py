from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.database.models import ModelRecord, Provider, Workflow
from accc.domain.enums import ApprovalAction
from accc.schemas.core import PolicyReasonOut
from accc.schemas.registry import (
    ModelOut,
    ProviderOut,
    ProviderPolicyOut,
    ProviderUpdate,
    ProviderUpdateResult,
    WorkerOut,
    WorkflowOut,
)
from accc.security import Principal
from accc.services import providers_ops, worker
from accc.services.approvals import pending_for_subject
from accc.services.errors import NotFound
from accc.services.policy import enable_check
from accc.services.runtime import Runtime

router = APIRouter(tags=["registry"])


def _provider_out(session: Session, runtime: Runtime, provider: Provider) -> ProviderOut:
    check = enable_check(runtime, provider)
    pending = pending_for_subject(session, ApprovalAction.ENABLE_TRIAL_PROVIDER, provider.id)
    policy = ProviderPolicyOut(
        can_enable=check.decision.allowed,
        needs_approval=check.needs_approval,
        reasons=[PolicyReasonOut(code=r.code, message=r.message) for r in check.decision.reasons],
    )
    return ProviderOut.model_validate(
        {
            **{c: getattr(provider, c) for c in ProviderOut.model_fields if hasattr(provider, c)},
            "policy": policy,
            "pending_approval_id": pending.id if pending else None,
        }
    )


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(request: Request, _: Principal = Depends(STAFF)) -> list[ProviderOut]:
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        return [_provider_out(session, runtime, p) for p in providers_ops.list_providers(session)]


@router.get("/providers/{provider_id}", response_model=ProviderOut)
def get_provider(provider_id: str, request: Request, _: Principal = Depends(STAFF)) -> ProviderOut:
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        return _provider_out(session, runtime, providers_ops.get_provider(session, provider_id))


@router.patch("/providers/{provider_id}", response_model=ProviderUpdateResult)
def update_provider(
    provider_id: str,
    body: ProviderUpdate,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> ProviderUpdateResult:
    """Operator only. Paid and unknown-cost providers can never be enabled."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        provider, approval = providers_ops.set_enabled(
            session, runtime, actor_of(principal), provider_id, body.enabled, body.note
        )
        session.flush()
        return ProviderUpdateResult(
            provider=_provider_out(session, runtime, provider),
            approval_id=approval.id if approval else None,
        )


@router.get("/models", response_model=list[ModelOut])
def list_models(request: Request, _: Principal = Depends(STAFF)) -> list[ModelOut]:
    with get_runtime(request).db.read() as session:
        rows = session.scalars(select(ModelRecord).order_by(ModelRecord.id))
        return [ModelOut.model_validate(r) for r in rows]


@router.get("/workflows", response_model=list[WorkflowOut])
def list_workflows(request: Request, _: Principal = Depends(STAFF)) -> list[WorkflowOut]:
    with get_runtime(request).db.read() as session:
        rows = session.scalars(select(Workflow).order_by(Workflow.key, Workflow.version.desc()))
        return [WorkflowOut.model_validate(r) for r in rows]


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
def get_workflow(workflow_id: str, request: Request, _: Principal = Depends(STAFF)) -> WorkflowOut:
    with get_runtime(request).db.read() as session:
        workflow = session.get(Workflow, workflow_id)
        if workflow is None:
            raise NotFound(f"workflow '{workflow_id}' not found")
        return WorkflowOut.model_validate(workflow)


@router.get("/workers", response_model=list[WorkerOut])
def list_workers(request: Request, _: Principal = Depends(STAFF)) -> list[WorkerOut]:
    with get_runtime(request).db.read() as session:
        return [
            WorkerOut.model_validate(
                {
                    **{c: getattr(r, c) for c in WorkerOut.model_fields if c != "online"},
                    "online": online,
                }
            )
            for r, online in worker.list_workers(session)
        ]
