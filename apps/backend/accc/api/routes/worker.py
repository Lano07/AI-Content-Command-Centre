"""Worker protocol endpoints (role: worker). See accc.services.worker for the rules."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from accc.api.deps import WORKER_ONLY, get_runtime
from accc.schemas.worker import (
    ClaimRequest,
    CompleteRequest,
    FailRequest,
    HeartbeatRequest,
    HeartbeatResponse,
    JobManifestOut,
    UploadResponse,
    WorkerAck,
)
from accc.security import Principal
from accc.services import worker

router = APIRouter(prefix="/worker", tags=["worker"])

LEASE_HEADER = "X-ACCC-Lease"


@router.post(
    "/claim",
    response_model=JobManifestOut,
    responses={204: {"description": "No job is waiting"}},
)
def claim(
    body: ClaimRequest, request: Request, _: Principal = Depends(WORKER_ONLY)
) -> Response | JobManifestOut:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        manifest = worker.claim(session, runtime, body)
    if manifest is None:
        return Response(status_code=204)
    return manifest


@router.get("/jobs/{job_id}/inputs/{asset_id}", response_class=FileResponse)
def download_input(
    job_id: str,
    asset_id: str,
    request: Request,
    lease: str | None = Header(default=None, alias=LEASE_HEADER),
    _: Principal = Depends(WORKER_ONLY),
) -> FileResponse:
    """Download one input file of a job this worker holds the lease for."""
    runtime = get_runtime(request)
    with runtime.db.read() as session:
        found = worker.input_file(session, runtime, job_id, lease, asset_id)
    return FileResponse(
        found.path, media_type=found.media_type, headers={"X-ACCC-SHA256": found.sha256}
    )


@router.post("/jobs/{job_id}/heartbeat", response_model=HeartbeatResponse)
def heartbeat(
    job_id: str,
    body: HeartbeatRequest,
    request: Request,
    lease: str | None = Header(default=None, alias=LEASE_HEADER),
    _: Principal = Depends(WORKER_ONLY),
) -> HeartbeatResponse:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        return worker.heartbeat(session, runtime, job_id, lease, body)


@router.put("/jobs/{job_id}/outputs/{filename}", response_model=UploadResponse, status_code=201)
async def upload_output(
    job_id: str,
    filename: str,
    request: Request,
    lease: str | None = Header(default=None, alias=LEASE_HEADER),
    role: str | None = Header(default=None, alias="X-ACCC-Output-Role"),
    sha256: str | None = Header(default=None, alias="X-ACCC-SHA256"),
    content_type: str | None = Header(default=None),
    _: Principal = Depends(WORKER_ONLY),
) -> UploadResponse:
    """Upload one output file (raw bytes). Checked before and after the body is received."""
    runtime = get_runtime(request)

    def prepare() -> worker.UploadTarget:
        with runtime.db.read() as session:
            return worker.prepare_upload(
                session, runtime, job_id, lease, filename, role, content_type
            )

    target = await run_in_threadpool(prepare)
    return await worker.receive_upload(target, request.stream(), sha256, content_type or "")


@router.post("/jobs/{job_id}/complete", response_model=WorkerAck)
def complete(
    job_id: str,
    body: CompleteRequest,
    request: Request,
    lease: str | None = Header(default=None, alias=LEASE_HEADER),
    _: Principal = Depends(WORKER_ONLY),
) -> WorkerAck:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        return worker.complete(session, runtime, job_id, lease, body)


@router.post("/jobs/{job_id}/fail", response_model=WorkerAck)
def fail(
    job_id: str,
    body: FailRequest,
    request: Request,
    lease: str | None = Header(default=None, alias=LEASE_HEADER),
    _: Principal = Depends(WORKER_ONLY),
) -> WorkerAck:
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        return worker.fail(session, runtime, job_id, lease, body)
