from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from accc.api.deps import STAFF, actor_of, get_runtime
from accc.domain.enums import ProjectStatus
from accc.schemas.core import (
    ApprovalOut,
    AssetOut,
    ChannelOut,
    JobOut,
    ProjectCreate,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdate,
)
from accc.schemas.pipeline import RequestOut, ScriptOut, SourceOut, StoryboardOut
from accc.security import Principal
from accc.services import (
    approvals,
    assets,
    jobs,
    productions,
    projects,
    scripts,
    sources,
    storyboards,
    studio,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectOut])
def list_projects(
    request: Request,
    channel_id: str | None = None,
    status: ProjectStatus | None = None,
    include_archived: bool = False,
    _: Principal = Depends(STAFF),
) -> list[ProjectOut]:
    with get_runtime(request).db.read() as session:
        rows = projects.list_projects(
            session, channel_id=channel_id, status=status, include_archived=include_archived
        )
        return [ProjectOut.model_validate(r) for r in rows]


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(
    body: ProjectCreate, request: Request, principal: Principal = Depends(STAFF)
) -> ProjectOut:
    with get_runtime(request).db.write() as session:
        project = projects.create_project(session, actor_of(principal), body)
        session.flush()
        return ProjectOut.model_validate(project)


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_project(
    project_id: str, request: Request, _: Principal = Depends(STAFF)
) -> ProjectDetailOut:
    with get_runtime(request).db.read() as session:
        project = projects.get_project(session, project_id)
        base = ProjectOut.model_validate(project).model_dump()
        return ProjectDetailOut(
            **base,
            channel=ChannelOut.model_validate(project.channel),
            jobs=[JobOut.model_validate(j) for j in jobs.list_jobs(session, project_id=project_id)],
            assets=[
                AssetOut.model_validate(a)
                for a in assets.list_assets(session, project_id=project_id)
            ],
            approvals=[
                ApprovalOut.model_validate(a)
                for a in approvals.list_approvals(session, project_id=project_id)
            ],
            requests=[
                RequestOut.model_validate(r)
                for r in studio.list_requests(session, project_id=project_id)
            ],
            sources=[
                SourceOut.model_validate(s) for s in sources.list_sources(session, project_id)
            ],
            scripts=[
                ScriptOut.model_validate(s) for s in scripts.list_scripts(session, project_id)
            ],
            storyboards=[
                StoryboardOut.model_validate(s)
                for s in storyboards.list_storyboards(session, project_id)
            ],
            productions=[
                productions.production_out(session, p)
                for p in productions.list_productions(session, project_id)
            ],
        )


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str, body: ProjectUpdate, request: Request, principal: Principal = Depends(STAFF)
) -> ProjectOut:
    with get_runtime(request).db.write() as session:
        project = projects.update_project(session, actor_of(principal), project_id, body)
        session.flush()
        return ProjectOut.model_validate(project)
