from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from accc.api.deps import STAFF, get_runtime
from accc.schemas.core import AuditEventOut
from accc.security import Principal
from accc.services import audit

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=list[AuditEventOut])
def list_audit_events(
    request: Request,
    subject_id: str | None = None,
    before_id: int | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(STAFF),
) -> list[AuditEventOut]:
    with get_runtime(request).db.read() as session:
        rows = audit.list_events(session, subject_id=subject_id, limit=limit, before_id=before_id)
        return [AuditEventOut.model_validate(r) for r in rows]
