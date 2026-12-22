"""Research sources, script and storyboard versions (Milestone 4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from accc.api.deps import OPERATOR_ONLY, STAFF, actor_of, get_runtime
from accc.schemas.pipeline import (
    AnimateRequest,
    EditorialOut,
    EditorialUpdate,
    ProduceRequest,
    ProductionOut,
    QualityReport,
    RenderRequest,
    SceneTakesOut,
    ScriptCreate,
    ScriptOut,
    SourceCreate,
    SourceOut,
    StoryboardCreate,
    StoryboardOut,
    TakeChoices,
)
from accc.security import Principal
from accc.services import (
    editorial,
    moving_scenes,
    productions,
    scripts,
    sources,
    storyboards,
    takes,
)
from accc.services.projects import get_project

router = APIRouter(tags=["pipeline"])


@router.get("/projects/{project_id}/sources", response_model=list[SourceOut])
def list_sources(
    project_id: str, request: Request, _: Principal = Depends(STAFF)
) -> list[SourceOut]:
    with get_runtime(request).db.read() as session:
        get_project(session, project_id)
        return [SourceOut.model_validate(s) for s in sources.list_sources(session, project_id)]


@router.post("/projects/{project_id}/sources", response_model=SourceOut, status_code=201)
def add_source(
    project_id: str, body: SourceCreate, request: Request, principal: Principal = Depends(STAFF)
) -> SourceOut:
    with get_runtime(request).db.write() as session:
        source = sources.add_source(session, actor_of(principal), project_id, body)
        session.flush()
        return SourceOut.model_validate(source)


@router.get("/projects/{project_id}/scripts", response_model=list[ScriptOut])
def list_scripts(
    project_id: str, request: Request, _: Principal = Depends(STAFF)
) -> list[ScriptOut]:
    with get_runtime(request).db.read() as session:
        get_project(session, project_id)
        return [ScriptOut.model_validate(s) for s in scripts.list_scripts(session, project_id)]


@router.post("/projects/{project_id}/scripts", response_model=ScriptOut, status_code=201)
def create_script(
    project_id: str, body: ScriptCreate, request: Request, principal: Principal = Depends(STAFF)
) -> ScriptOut:
    """Write a new script version; it waits for the operator's review."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        script = scripts.create_script(session, runtime, actor_of(principal), project_id, body)
        session.flush()
        return ScriptOut.model_validate(script)


@router.get("/scripts/{script_id}", response_model=ScriptOut)
def get_script(script_id: str, request: Request, _: Principal = Depends(STAFF)) -> ScriptOut:
    with get_runtime(request).db.read() as session:
        return ScriptOut.model_validate(scripts.get_script(session, script_id))


@router.get("/projects/{project_id}/storyboards", response_model=list[StoryboardOut])
def list_storyboards(
    project_id: str, request: Request, _: Principal = Depends(STAFF)
) -> list[StoryboardOut]:
    with get_runtime(request).db.read() as session:
        get_project(session, project_id)
        return [
            StoryboardOut.model_validate(s)
            for s in storyboards.list_storyboards(session, project_id)
        ]


@router.post("/projects/{project_id}/storyboards", response_model=StoryboardOut, status_code=201)
def create_storyboard(
    project_id: str,
    body: StoryboardCreate,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> StoryboardOut:
    """Split the approved script into scenes; the new version waits for review."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        storyboard = storyboards.create_storyboard(
            session, runtime, actor_of(principal), project_id, body
        )
        session.flush()
        return StoryboardOut.model_validate(storyboard)


@router.get("/storyboards/{storyboard_id}", response_model=StoryboardOut)
def get_storyboard(
    storyboard_id: str, request: Request, _: Principal = Depends(STAFF)
) -> StoryboardOut:
    with get_runtime(request).db.read() as session:
        return StoryboardOut.model_validate(storyboards.get_storyboard(session, storyboard_id))


@router.post("/storyboards/{storyboard_id}/produce", response_model=ProductionOut, status_code=201)
def produce(
    storyboard_id: str,
    body: ProduceRequest,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> ProductionOut:
    """Create the narration and image jobs of an approved storyboard (each waits for approval)."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        production = productions.produce(session, runtime, actor_of(principal), storyboard_id, body)
        session.flush()
        return productions.production_out(session, production)


@router.get("/projects/{project_id}/productions", response_model=list[ProductionOut])
def list_productions(
    project_id: str, request: Request, _: Principal = Depends(STAFF)
) -> list[ProductionOut]:
    with get_runtime(request).db.read() as session:
        get_project(session, project_id)
        return [
            productions.production_out(session, p)
            for p in productions.list_productions(session, project_id)
        ]


@router.get("/productions/{production_id}", response_model=ProductionOut)
def get_production(
    production_id: str, request: Request, _: Principal = Depends(STAFF)
) -> ProductionOut:
    with get_runtime(request).db.read() as session:
        return productions.production_out(
            session, productions.get_production(session, production_id)
        )


@router.post("/productions/{production_id}/animate", response_model=ProductionOut)
def animate(
    production_id: str,
    body: AnimateRequest,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> ProductionOut:
    """Create the job(s) that turn the chosen pictures into video clips (each waits for
    approval)."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        production = moving_scenes.animate(
            session, runtime, actor_of(principal), production_id, body
        )
        session.flush()
        return productions.production_out(session, production)


@router.post("/productions/{production_id}/render", response_model=ProductionOut)
def render(
    production_id: str,
    body: RenderRequest,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> ProductionOut:
    """Create the video job from the approved narration and images (it waits for approval)."""
    runtime = get_runtime(request)
    with runtime.db.write() as session:
        production = productions.render(session, runtime, actor_of(principal), production_id, body)
        session.flush()
        return productions.production_out(session, production)


@router.get("/assets/{asset_id}/editorial", response_model=EditorialOut)
def get_checklist(asset_id: str, request: Request, _: Principal = Depends(STAFF)) -> EditorialOut:
    """A video's editorial checklist, with the automatic items worked out now."""
    with get_runtime(request).db.read() as session:
        return editorial.checklist(session, asset_id)


@router.put("/assets/{asset_id}/editorial", response_model=EditorialOut)
def update_checklist(
    asset_id: str,
    body: EditorialUpdate,
    request: Request,
    principal: Principal = Depends(OPERATOR_ONLY),
) -> EditorialOut:
    """Tick checklist items and record the synthetic-content decision (operator only)."""
    with get_runtime(request).db.write() as session:
        return editorial.update(session, actor_of(principal), asset_id, body)


@router.post("/assets/{asset_id}/editorial/report", response_model=EditorialOut)
def add_report(
    asset_id: str, body: QualityReport, request: Request, principal: Principal = Depends(STAFF)
) -> EditorialOut:
    """The quality reviewer's report on a video. It informs the operator; it decides nothing."""
    with get_runtime(request).db.write() as session:
        return editorial.add_report(session, actor_of(principal), asset_id, body)


@router.get("/productions/{production_id}/takes", response_model=list[SceneTakesOut])
def list_takes(
    production_id: str, request: Request, _: Principal = Depends(STAFF)
) -> list[SceneTakesOut]:
    """Every take and clip of every scene, and which one the video will use."""
    with get_runtime(request).db.read() as session:
        return takes.takes_out(session, productions.get_production(session, production_id))


@router.put("/productions/{production_id}/takes", response_model=list[SceneTakesOut])
def choose_takes(
    production_id: str,
    body: TakeChoices,
    request: Request,
    principal: Principal = Depends(STAFF),
) -> list[SceneTakesOut]:
    """Choose the take each scene uses, and whether its clip plays:
    ``{"choices": {"3": "ast_..."}, "clips": {"4": null}}`` (null: the still picture)."""
    with get_runtime(request).db.write() as session:
        production = productions.get_production(session, production_id)
        takes.choose_takes(session, actor_of(principal), production, body)
        session.flush()
        return takes.takes_out(session, production)
