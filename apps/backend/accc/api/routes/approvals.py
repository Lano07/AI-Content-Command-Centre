from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.domain.enums import ApprovalStatus
from accc.schemas.core import ApprovalDecision, ApprovalOut
from accc.security import Principal
from accc.services import approvals, decisions

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalOut])
def list_approvals(
    request: Request,
    status: ApprovalStatus | None = None,
    project_id: str | None = None,
    subject_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(STAFF),
) -> list[ApprovalOut]:
    with get_runtime(request).db.read() as session:
        rows = approvals.list_approvals(
            session, status=status, project_id=project_id, subject_id=subject_id, limit=limit
        )
        return [ApprovalOut.model_validate(r) for r in rows]


@router.get("/{approval_id}", response_model=ApprovalOut)
def get_approval(approval_id: str, request: Request, _: Principal = Depends(STAFF)) -> ApprovalOut:
    with get_runtime(request).db.read() as session:
        return ApprovalOut.model_validate(approvals.get_approval(session, approval_id))


@router.post("/{approval_id}/decision", response_model=ApprovalOut)
def decide(
    approval_id: str,
    body: ApprovalDecision,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> ApprovalOut:
    """Operator only. Agents and workers can never approve anything."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        approval = decisions.decide(session, runtime, actor_of(principal), approval_id, body)
        return ApprovalOut.model_validate(approval)
