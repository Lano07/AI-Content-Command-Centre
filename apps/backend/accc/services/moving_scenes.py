"""Moving scenes: turning a production's pictures into short video clips (ADR-037).

Once the narration and the pictures are approved, ``animate`` creates the job(s) that bring
scenes to life: a scene's chosen picture becomes the first frame of a clip, and the
storyboard's "action" says what moves in it. Each clip is asked for at the length its scene
is on screen, worked out from the narration's word timings the way the renderer does.

A scene without a clip keeps its picture (with a camera move), so a Short can always be
rendered, and one scene can be tried before the rest. Like every job, a clip job waits for
the operator's approval and passes the spend and licence policy.
"""

from __future__ import annotations

import json
from itertools import pairwise
from typing import Any

from sqlalchemy.orm import Session

from accc.database.models import Asset, Job, Production, Storyboard
from accc.domain.actors import Actor
from accc.domain.enums import ImageSource, ProductionStatus
from accc.domain.writing import SCENES_PER_CLIP_JOB, chunks
from accc.schemas.core import JobCreate, JobInputIn
from accc.schemas.pipeline import AnimateRequest
from accc.services import audit, takes
from accc.services.assets import asset_path
from accc.services.errors import Conflict, Invalid
from accc.services.jobs import create_job
from accc.services.productions import (
    approved_outputs,
    check_current,
    get_production,
    refuse_if_rendered,
)
from accc.services.projects import get_project
from accc.services.runtime import Runtime
from accc.services.storyboards import get_storyboard
from accc_worker.render import RenderSettings, SceneTimingError, scene_cuts

CLIP_WORKFLOW = "video.wan-scenes"
#: The shortest and longest clip the workflow makes (a longer scene slows its clip down,
#: then holds the last frame; see ``accc_worker.render.clip_timing``).
SHORTEST_CLIP_SECONDS, LONGEST_CLIP_SECONDS = 1.0, 7.5
#: A transition shows two scenes at once, so a clip lasts a little longer than its scene.
CLIP_MARGIN_SECONDS = 0.4
#: The storyboard's camera moves, in the words a video model understands.
CAMERA_MOVES = {
    "push_in": "The camera slowly pushes in.",
    "pull_out": "The camera slowly pulls back.",
    "pan_left": "The camera slowly pans left.",
    "pan_right": "The camera slowly pans right.",
    "pan_up": "The camera slowly tilts up.",
    "pan_down": "The camera slowly tilts down.",
    "still": "The camera stays still.",
}


def movement(scene: dict[str, Any], action: str = "") -> str:
    """What the video model is told: what moves in the scene, then the camera's move."""
    text = (action or str(scene.get("action") or "")).strip()
    if not text:  # an older storyboard: describe the picture and let it breathe
        text = f"{str(scene['visual']).strip().rstrip('.')}. Gentle, natural movement"
    camera = CAMERA_MOVES.get(str(scene.get("motion", "auto")), "")
    if "camera" in text.lower():
        camera = ""
    return " ".join(part for part in (text.rstrip(".") + ".", camera) if part)


def scene_seconds(
    runtime: Runtime, narration: Asset, timings: Asset, storyboard: Storyboard
) -> list[float]:
    """How long each scene's clip must last, transitions included."""
    try:
        words = json.loads(asset_path(runtime, timings).read_text(encoding="utf-8"))["words"]
        cuts = scene_cuts([int(scene["words"]) for scene in storyboard.scenes], words)
        spoken = float((narration.meta or {}).get("duration_seconds") or words[-1]["end"])
        end = spoken + RenderSettings.end_padding
    except (ValueError, KeyError, TypeError, SceneTimingError) as error:
        raise Conflict(
            f"the narration's timings do not fit the storyboard: {error}", code="not_ready"
        ) from None
    return [
        round(min(max(b - a + CLIP_MARGIN_SECONDS, SHORTEST_CLIP_SECONDS), LONGEST_CLIP_SECONDS), 2)
        for a, b in pairwise([*cuts, end])
    ]


def _wanted(
    session: Session, production: Production, storyboard: Storyboard, data: AnimateRequest
) -> dict[int, Asset]:
    """The scenes to bring to life, each with the picture its clip starts from."""
    by_scene = takes.scene_takes(session, production, storyboard)
    clips = takes.scene_clips(session, production)
    busy = takes.scenes_in_progress(session, production)
    numbers = sorted(set(data.scenes or by_scene))
    unknown = [n for n in numbers if n not in by_scene]
    if unknown:
        raise Invalid(
            f"there is no scene {unknown[0]} in this storyboard (it has {len(by_scene)})",
            code="invalid_scene",
        )
    wanted: dict[int, Asset] = {}
    for scene in numbers:
        picture = takes.chosen_take(production, scene, by_scene[scene])
        if picture is None:
            raise Conflict(f"scene {scene} has no approved picture", code="not_ready")
        if scene in busy:
            if data.scenes:
                raise Conflict(
                    f"scene {scene} already has a clip on its way or waiting for review",
                    code="busy",
                )
            continue
        if not data.scenes and (
            takes.wants_picture(production, scene)
            or takes.chosen_clip(session, production, scene, picture, clips.get(scene, []))
        ):
            continue
        wanted[scene] = picture
    if not wanted:
        raise Conflict(
            "every scene already has its clip, or one on its way; name the scenes to make again",
            code="nothing_to_animate",
        )
    return wanted


def animate(
    session: Session, runtime: Runtime, actor: Actor, production_id: str, data: AnimateRequest
) -> Production:
    """Create the job(s) that turn the chosen pictures into video clips."""
    production = get_production(session, production_id)
    if production.status != ProductionStatus.ACTIVE:
        raise Conflict("this production was replaced by a newer one", code="superseded")
    if production.settings.get("animated"):
        raise Invalid(
            "the characters of an episode already move; clips are made for Shorts",
            code="not_for_episodes",
        )
    if production.image_source == ImageSource.PLACEHOLDER:
        raise Invalid(
            "placeholder pictures are for trying out the steps; clips need real pictures",
            code="placeholder_pictures",
        )
    project = get_project(session, production.project_id)
    storyboard = get_storyboard(session, production.storyboard_id)
    check_current(session, storyboard)
    refuse_if_rendered(session, production, "making new clips")

    spoken = {
        asset.role: asset
        for asset in approved_outputs(
            session, session.get(Job, production.narration_job_id), "narration"
        )
    }
    if "narration" not in spoken or "timings" not in spoken:
        raise Conflict("the narration job did not produce narration and timings", code="not_ready")
    for job_id in production.image_job_ids:
        approved_outputs(session, session.get(Job, job_id), "image")
    wanted = _wanted(session, production, storyboard, data)
    stray = [key for key in data.actions if not key.isdigit() or int(key) not in wanted]
    if stray:
        raise Invalid(
            f"'actions' names scene {stray[0]!r}, which this run does not make",
            code="invalid_scene",
        )

    seconds = scene_seconds(runtime, spoken["narration"], spoken["timings"], storyboard)
    actions = {int(key): text for key, text in data.actions.items()}
    created: list[dict[str, Any]] = []
    for group in chunks(sorted(wanted), SCENES_PER_CLIP_JOB):
        parameters: dict[str, Any] = {
            "motions": [
                movement(storyboard.scenes[scene - 1], actions.get(scene, "")) for scene in group
            ],
            "seconds": [seconds[scene - 1] for scene in group],
        }
        if data.seed is not None:
            parameters["seed"] = data.seed
        job = create_job(
            session,
            runtime,
            actor,
            JobCreate(
                project_id=project.id,
                workflow_id=CLIP_WORKFLOW,
                title=f"Moving {_scene_list(group)}",
                parameters=parameters,
                inputs=[JobInputIn(role="pictures", asset_id=wanted[scene].id) for scene in group],
            ),
        )
        created.append({"job_id": job.id, "scenes": group})

    # A scene made again plays its newest clip, whatever was chosen for it before.
    chosen = {
        key: value
        for key, value in (production.settings.get("clip_choices") or {}).items()
        if int(key) not in wanted
    }
    production.settings = {
        **production.settings,
        "clip_jobs": [*(production.settings.get("clip_jobs") or []), *created],
        "clip_choices": chosen,
    }
    audit.record(
        session,
        actor,
        "production.animate",
        "project",
        project.id,
        {
            "production_id": production.id,
            "scenes": sorted(wanted),
            "jobs": [entry["job_id"] for entry in created],
        },
    )
    return production


def _scene_list(scenes: list[int]) -> str:
    """'scene 3', 'scenes 1-8' or 'scenes 2, 5, 9'."""
    if len(scenes) == 1:
        return f"scene {scenes[0]}"
    if scenes[-1] - scenes[0] == len(scenes) - 1:
        return f"scenes {scenes[0]}-{scenes[-1]}"
    return "scenes " + ", ".join(map(str, scenes))
