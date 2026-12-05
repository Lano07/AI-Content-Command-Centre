"""Storyboard versions: the approved script split into scenes, each with a picture (ADR-025).

A storyboard reuses the script's exact words, in order, so the renderer can start each
scene's image when its first word is spoken. Each version waits for the operator's review
before narration and images are made from it.
"""

from __future__ import annotations

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import Approval, Storyboard
from accc.domain.actors import Actor
from accc.domain.enums import ApprovalAction, CheckSeverity, DraftStatus
from accc.domain.originality import Finding
from accc.domain.writing import (
    SCENES_PER_IMAGE_JOB,
    estimate_seconds,
    scene_problems,
    scene_word_counts,
)
from accc.ids import new_id
from accc.schemas.pipeline import StoryboardCreate
from accc.services import audit, characters, drafts
from accc.services.errors import Conflict, Invalid, NotFound
from accc.services.projects import get_project
from accc.services.runtime import Runtime
from accc.services.scripts import current_script, profile_number

#: A scene shorter than this flashes past.
SHORTEST_SCENE_SECONDS = 1.5
#: A picture held longer than this slows a Short down.
LONGEST_SCENE_SECONDS = 4.5


def list_storyboards(session: Session, project_id: str) -> list[Storyboard]:
    return list(
        session.scalars(
            select(Storyboard)
            .where(Storyboard.project_id == project_id)
            .order_by(Storyboard.version.desc())
        )
    )


def get_storyboard(session: Session, storyboard_id: str) -> Storyboard:
    storyboard = session.get(Storyboard, storyboard_id)
    if storyboard is None:
        raise NotFound(f"storyboard '{storyboard_id}' not found")
    return storyboard


def current_storyboard(session: Session, project_id: str) -> Storyboard | None:
    found = drafts.current_approved(session, Storyboard, project_id)
    return found if isinstance(found, Storyboard) else None


def _findings(
    data: StoryboardCreate, counts: list[int], speed: float, *, episode: bool = False
) -> list[Finding]:
    findings: list[Finding] = []
    visuals = [" ".join(scene.visual.lower().split()) for scene in data.scenes]
    repeated = [str(i + 1) for i, visual in enumerate(visuals) if visuals.count(visual) > 1]
    if repeated:
        findings.append(
            Finding(
                "repeated_visuals",
                CheckSeverity.NOTICE,
                f"scenes {', '.join(repeated)} describe the same picture",
            )
        )
    brief = [
        str(i + 1)
        for i, count in enumerate(counts)
        if estimate_seconds(count, speed) < SHORTEST_SCENE_SECONDS
    ]
    if brief:
        findings.append(
            Finding(
                "brief_scenes",
                CheckSeverity.NOTICE,
                f"scenes {', '.join(brief)} last under {SHORTEST_SCENE_SECONDS}s each",
            )
        )
    long = [
        str(i + 1)
        for i, count in enumerate(counts)
        if estimate_seconds(count, speed) > LONGEST_SCENE_SECONDS and not episode
    ]
    if long:
        findings.append(
            Finding(
                "long_scenes",
                CheckSeverity.NOTICE,
                f"scenes {', '.join(long)} last over {LONGEST_SCENE_SECONDS:.0f}s each; Shorts "
                "feel livelier at 2-3 seconds a picture: consider splitting them",
            )
        )
    jobs = math.ceil(len(data.scenes) / SCENES_PER_IMAGE_JOB)
    if jobs > 1:
        findings.append(
            Finding(
                "several_image_jobs",
                CheckSeverity.NOTICE,
                f"{len(data.scenes)} scenes need {jobs} image jobs "
                f"({SCENES_PER_IMAGE_JOB} scenes each)",
            )
        )
    return findings


def create_storyboard(
    session: Session, runtime: Runtime, actor: Actor, project_id: str, data: StoryboardCreate
) -> Storyboard:
    project = get_project(session, project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    script = current_script(session, project.id)
    if script is None:
        raise Conflict(
            "the project has no approved script yet; a storyboard is made from the approved script",
            code="no_approved_script",
        )
    if data.script_id and data.script_id != script.id:
        raise Conflict(
            f"'{data.script_id}' is not the project's current approved script "
            f"(that is v{script.version}, {script.id})",
            code="stale_script",
        )
    narrations = [scene.narration for scene in data.scenes]
    problems = scene_problems(script.body, narrations)
    if problems:
        raise Invalid(
            "the scenes do not match the approved script",
            code="scenes_do_not_match_script",
            problems=problems,
        )
    counts = scene_word_counts(narrations)
    speed = profile_number(project.channel.profile or {}, "speed", 1.0)
    cast = characters.resolve_cast(session, project, data.scenes)
    episode = any(entry["speaker"] or entry["cast"] for entry in cast)
    findings = _findings(data, counts, speed, episode=episode)

    version = drafts.next_version(session, Storyboard, project.id)
    replaced = drafts.supersede_pending(session, Storyboard, project.id, f"storyboard v{version}")
    scenes = [
        {
            "narration": scene.narration,
            "visual": scene.visual,
            "notes": scene.notes,
            "words": n,
            "motion": scene.motion,
            **entry,
        }
        for scene, n, entry in zip(data.scenes, counts, cast, strict=True)
    ]
    storyboard = Storyboard(
        id=new_id("sbd"),
        project_id=project.id,
        script_id=script.id,
        version=version,
        style=data.style,
        negative_prompt=data.negative_prompt,
        scenes=scenes,
        notes=data.notes,
        checks=[finding.to_dict() for finding in findings],
        status=DraftStatus.PENDING_APPROVAL,
        created_by=actor.label,
    )
    session.add(storyboard)
    drafts.request_review(
        session,
        runtime,
        actor,
        storyboard,
        action=ApprovalAction.APPROVE_STORYBOARD,
        project=project,
        title=f"Storyboard v{version}: {project.title}",
        summary=f"{len(scenes)} scenes from script v{script.version} of '{project.title}'",
        details={
            "storyboard_id": storyboard.id,
            "version": version,
            "script_id": script.id,
            "script_version": script.version,
            "style": data.style,
            "negative_prompt": data.negative_prompt,
            "scenes": scenes,
            "notes": data.notes,
            "checks": storyboard.checks,
        },
    )
    audit.record(
        session,
        actor,
        "storyboard.created",
        "storyboard",
        storyboard.id,
        {"project_id": project.id, "version": version, "superseded": replaced},
    )
    return storyboard


def decide_storyboard(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    drafts.decide(session.get(Storyboard, approval.subject_id), "storyboard", approved)
