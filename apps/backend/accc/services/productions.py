"""Productions: from an approved storyboard to narration, scene images and a video (ADR-025).

``produce`` creates the narration job and the image job(s) for an approved storyboard.
Between the two, ``services.moving_scenes`` can turn the pictures into clips (ADR-037), and
``services.takes`` knows which picture or clip each scene uses. ``render`` creates the
video job once the results are approved, with the scenes in order and the timing that starts
each one on its first word. Every job still waits for the operator's approval and passes
the spend and licence policy, like any other job; a production only saves typing and
mistakes. The agent runs these steps through the CLI; the operator can run them from the
dashboard too.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import Asset, Job, Production, Project, Script, Storyboard
from accc.domain.actors import Actor
from accc.domain.enums import (
    AssetStatus,
    DraftStatus,
    ImageSource,
    JobStatus,
    ProductionStatus,
)
from accc.domain.files import FINISHED_VIDEO_ROLE, SCENE_CLIP_ROLE
from accc.domain.job_states import ACTIVE
from accc.domain.voices import DEFAULT_VOICE
from accc.domain.writing import SCENES_PER_IMAGE_JOB, chunks
from accc.ids import new_id
from accc.schemas.core import JobCreate, JobInputIn
from accc.schemas.pipeline import ProduceRequest, ProductionOut, RenderRequest
from accc.services import audit, characters, takes
from accc.services.errors import Conflict, Invalid, NotFound
from accc.services.jobs import cancel_job, create_job, refusal
from accc.services.projects import get_project
from accc.services.runtime import Runtime
from accc.services.scripts import current_script, profile_number
from accc.services.storyboards import current_storyboard, get_storyboard, scenes_move

NARRATION_WORKFLOW = "voice.kokoro-narration"
IMAGE_WORKFLOWS = {
    ImageSource.SDXL: "image.sdxl-scenes",
    ImageSource.PLACEHOLDER: "mock.placeholder-image",
}
RENDER_WORKFLOW = "editing.vertical-short"
#: Milestone 5: characters over backgrounds (when a storyboard puts a cast on screen).
EPISODE_WORKFLOW = "editing.animated-episode"
#: Added to a background's picture when characters will stand on it.
EMPTY_SETTING = "empty setting with no people or characters"
#: The longest animated episode the renderer allows.
LONGEST_EPISODE_SECONDS = 1200
#: Render v3 style settings a channel profile (or a render request) may set.
STYLE_KEYS = (
    "caption_style",
    "caption_highlight",
    "caption_uppercase",
    "transition",
    "grade",
    "whoosh",
    "whoosh_volume_db",
)
#: The renderer refuses videos longer than this (YouTube Shorts last at most 3 minutes).
LONGEST_VIDEO_SECONDS = 180


def list_productions(session: Session, project_id: str) -> list[Production]:
    return list(
        session.scalars(
            select(Production)
            .where(Production.project_id == project_id)
            .order_by(Production.created_at.desc(), Production.id.desc())
        )
    )


def get_production(session: Session, production_id: str) -> Production:
    production = session.get(Production, production_id)
    if production is None:
        raise NotFound(f"production '{production_id}' not found")
    return production


# -- produce --------------------------------------------------------------------------------


def check_current(session: Session, storyboard: Storyboard) -> Script:
    """The storyboard must be approved, current, and made from the current script."""
    if storyboard.status != DraftStatus.APPROVED:
        raise Conflict(
            f"storyboard v{storyboard.version} is {storyboard.status}, not approved",
            code="storyboard_not_approved",
        )
    newest = current_storyboard(session, storyboard.project_id)
    if newest is None or newest.id != storyboard.id:
        version = newest.version if newest else "?"
        raise Conflict(
            f"storyboard v{storyboard.version} is not the project's current approved storyboard "
            f"(v{version})",
            code="stale_storyboard",
        )
    script = session.get(Script, storyboard.script_id)
    current = current_script(session, storyboard.project_id)
    if script is None or current is None or current.id != script.id:
        raise Conflict(
            f"storyboard v{storyboard.version} was made from an older script; write a new "
            "storyboard from the current approved script",
            code="stale_storyboard",
        )
    return script


def _music_asset(session: Session, project_id: str, asset_id: str | None) -> Asset | None:
    if asset_id is None:
        return None
    asset = session.get(Asset, asset_id)
    if asset is None or asset.project_id != project_id or asset.role != "music":
        raise Invalid(
            f"'{asset_id}' is not a music file of this project (add one from the library first)",
            code="invalid_music",
        )
    if asset.status != AssetStatus.APPROVED:
        raise Invalid(f"music '{asset.filename}' is not approved", code="invalid_music")
    return asset


def _image_source(value: ImageSource | None, profile: dict[str, Any]) -> ImageSource:
    if value is not None:
        return value
    try:
        return ImageSource(str(profile.get("image_source", ImageSource.SDXL)))
    except ValueError:
        raise Invalid(
            f"the channel profile's image_source '{profile.get('image_source')}' is not one of "
            f"{', '.join(ImageSource)}",
            code="invalid_profile",
        ) from None


def _moving_scenes(
    value: bool | None, profile: dict[str, Any], source: ImageSource, animated: bool
) -> bool:
    """Whether this production's pictures should become clips before the render: the
    request, else the channel profile, else yes. Never for placeholders (not worth the free
    GPU time) or for episodes (their characters already move)."""
    if animated or source != ImageSource.SDXL:
        return False
    if value is not None:
        return value
    return scenes_move(profile)


def produce(
    session: Session, runtime: Runtime, actor: Actor, storyboard_id: str, data: ProduceRequest
) -> Production:
    """Create the narration and image jobs for an approved storyboard."""
    storyboard = get_storyboard(session, storyboard_id)
    project = get_project(session, storyboard.project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    script = check_current(session, storyboard)
    profile = project.channel.profile or {}
    source = _image_source(data.images, profile)
    music = _music_asset(session, project.id, data.music_asset_id)

    scenes = storyboard.scenes
    dialogue = any(scene.get("speaker") for scene in scenes)
    animated = any(scene.get("cast") for scene in scenes)
    aspect = "landscape" if animated and profile.get("aspect") != "vertical" else "vertical"
    narration: dict[str, Any] = {"text": script.body}
    voice = data.voice or profile.get("voice")
    if isinstance(voice, str) and voice:
        narration["voice"] = voice
    speed = data.speed or profile_number(profile, "speed", 0)
    if speed:
        narration["speed"] = speed
    if dialogue:
        # Each scene's words in its speaker's voice; the narrator speaks the rest.
        narration = {"lines": _dialogue_lines(session, scenes, narration)}
    narration_job = create_job(
        session,
        runtime,
        actor,
        JobCreate(
            project_id=project.id,
            workflow_id=NARRATION_WORKFLOW,
            title=f"Narration (script v{script.version})",
            parameters=narration,
        ),
    )

    image_jobs: list[Job] = []
    job_scenes: list[list[int]] = []
    if source == ImageSource.SDXL:
        style = storyboard.style or profile.get("image_style")
        negative = storyboard.negative_prompt or profile.get("negative_prompt")
        per_scene = profile.get("takes", 1)
        sharpen = profile.get("sharpen", True)
        for index, group in enumerate(chunks(scenes, SCENES_PER_IMAGE_JOB)):
            first = index * SCENES_PER_IMAGE_JOB + 1
            job_scenes.append(list(range(first, first + len(group))))
            parameters: dict[str, Any] = {"scenes": [_background(scene) for scene in group]}
            if aspect == "landscape":
                parameters["size"] = "1344x768"
            if isinstance(style, str) and style:
                parameters["style"] = style
            if isinstance(negative, str) and negative:
                parameters["negative_prompt"] = negative
            if isinstance(per_scene, int) and not isinstance(per_scene, bool):
                parameters["takes"] = per_scene
            if isinstance(sharpen, bool):
                parameters["sharpen"] = sharpen
            image_jobs.append(
                create_job(
                    session,
                    runtime,
                    actor,
                    JobCreate(
                        project_id=project.id,
                        workflow_id=IMAGE_WORKFLOWS[source],
                        title=f"Scenes {first}-{first + len(group) - 1}",
                        parameters=parameters,
                    ),
                )
            )
    else:
        for number, scene in enumerate(scenes, start=1):
            job_scenes.append([number])
            image_jobs.append(
                create_job(
                    session,
                    runtime,
                    actor,
                    JobCreate(
                        project_id=project.id,
                        workflow_id=IMAGE_WORKFLOWS[source],
                        title=f"Scene {number} (placeholder)",
                        parameters={
                            "prompt": _background(scene),
                            "width": 1920 if aspect == "landscape" else 1080,
                            "height": 1080 if aspect == "landscape" else 1920,
                        },
                    ),
                )
            )

    for older in list_productions(session, project.id):
        if older.status == ProductionStatus.ACTIVE:
            older.status = ProductionStatus.SUPERSEDED
            _close_requests(session, runtime, actor, older)
    production = Production(
        id=new_id("prd"),
        project_id=project.id,
        storyboard_id=storyboard.id,
        status=ProductionStatus.ACTIVE,
        image_source=source,
        settings={
            "voice": narration.get("voice"),
            "speed": narration.get("speed"),
            "music_asset_id": music.id if music else None,
            # Which storyboard scenes each image job draws, and the take chosen per scene.
            "job_scenes": job_scenes,
            "choices": {},
            # Whether to bring the scenes to life, the jobs that did, and the clip chosen per
            # scene (none: the still picture).
            "moving_scenes": _moving_scenes(data.moving_scenes, profile, source, animated),
            "clip_jobs": [],
            "clip_choices": {},
            # Milestone 5: dialogue, characters on screen, and their pictures in this project.
            "dialogue": dialogue,
            "animated": animated,
            "aspect": aspect,
            "cast": _cast_pictures(session, runtime, actor, project, scenes) if animated else {},
        },
        narration_job_id=narration_job.id,
        image_job_ids=[job.id for job in image_jobs],
        created_by=actor.label,
    )
    session.add(production)
    audit.record(
        session,
        actor,
        "production.started",
        "project",
        project.id,
        {
            "production_id": production.id,
            "storyboard_id": storyboard.id,
            "images": str(source),
            "jobs": [narration_job.id, *production.image_job_ids],
        },
    )
    return production


def _close_requests(
    session: Session, runtime: Runtime, actor: Actor, production: Production
) -> None:
    """A replaced production's jobs that still wait for approval have no purpose any more."""
    job_ids = [
        production.narration_job_id,
        *production.image_job_ids,
        *(job_id for job_id, _ in takes.clip_jobs(production)),
        production.render_job_id,
    ]
    for job_id in job_ids:
        job = session.get(Job, job_id) if job_id else None
        if job is not None and job.status == JobStatus.AWAITING_APPROVAL:
            cancel_job(session, runtime, actor, job.id, "replaced by a newer production")


def _dialogue_lines(
    session: Session, scenes: list[dict[str, Any]], narrator: dict[str, Any]
) -> list[dict[str, Any]]:
    lines = []
    for scene in scenes:
        line: dict[str, Any] = {"text": scene["narration"]}
        if scene.get("speaker"):
            version = characters.version_by_number(
                session, scene["speaker"], int(scene["speaker_version"])
            )
            line["voice"] = (version.voice or {}).get("voice", DEFAULT_VOICE)
            line["speed"] = (version.voice or {}).get("speed", 1.0)
        else:
            line["voice"] = narrator.get("voice", DEFAULT_VOICE)
            if narrator.get("speed"):
                line["speed"] = narrator["speed"]
        lines.append(line)
    return lines


def _background(scene: dict[str, Any]) -> str:
    """A scene's picture; where characters will stand on it, an empty setting."""
    visual = str(scene["visual"])
    return f"{visual}, {EMPTY_SETTING}" if scene.get("cast") else visual


def _cast_pictures(
    session: Session, runtime: Runtime, actor: Actor, project: Project, scenes: list[dict[str, Any]]
) -> dict[str, dict[str, str]]:
    """Copy each character version's cut-outs into the project: {"chr_..:1": {pose: asset id}}."""
    pictures: dict[str, dict[str, str]] = {}
    for scene in scenes:
        for member in scene.get("cast") or []:
            key = f"{member['character_id']}:{member['version']}"
            if key in pictures:
                continue
            version = characters.version_by_number(
                session, member["character_id"], int(member["version"])
            )
            copied = characters.cast_into_project(
                session, runtime.settings, actor, project, version
            )
            pictures[key] = {pose: asset.id for pose, asset in copied.items()}
    return pictures


def _scene_cast(
    production: Production, storyboard: Storyboard
) -> tuple[list[list[dict[str, Any]]], list[str]]:
    """The render's ``scene_cast`` and its character pictures, in order of first appearance."""
    pictures = production.settings.get("cast") or {}
    order: list[str] = []
    scene_cast: list[list[dict[str, Any]]] = []
    for scene in storyboard.scenes:
        entries = []
        for member in scene.get("cast") or []:
            asset_id = pictures[f"{member['character_id']}:{member['version']}"][member["pose"]]
            if asset_id not in order:
                order.append(asset_id)
            entries.append(
                {
                    "character": order.index(asset_id),
                    "position": member["position"],
                    "enter": member["enter"],
                    "speaking": scene.get("speaker") == member["character_id"],
                    "scale": member["scale"],
                    "flip": member["flip"],
                }
            )
        scene_cast.append(entries)
    return scene_cast, order


# -- render ----------------------------------------------------------------------------------


def approved_outputs(session: Session, job: Job | None, what: str) -> list[Asset]:
    if job is None:
        raise Conflict(f"the {what} job is missing", code="not_ready")
    if job.status != JobStatus.COMPLETED:
        raise Conflict(f"the {what} job is {job.status}, not completed", code="not_ready")
    assets = list(
        session.scalars(select(Asset).where(Asset.job_id == job.id).order_by(Asset.filename))
    )
    if any(asset.status == AssetStatus.PENDING_REVIEW for asset in assets):
        raise Conflict(f"the {what} results wait for your review", code="not_ready")
    approved = [asset for asset in assets if asset.status == AssetStatus.APPROVED]
    if not approved:
        raise Conflict(f"the {what} results were rejected: produce again", code="not_ready")
    return approved


def refuse_if_rendered(session: Session, production: Production, before: str) -> None:
    """Nothing changes under a render, or behind a video that was not rejected."""
    previous = session.get(Job, production.render_job_id) if production.render_job_id else None
    if previous is None:
        return
    if previous.status in ACTIVE:
        raise Conflict("a render of this production is already on its way", code="busy")
    statuses = {v.status for v in _outputs_of(session, previous.id, FINISHED_VIDEO_ROLE)}
    if AssetStatus.APPROVED in statuses:
        raise Conflict(
            "this production's video is approved and stays as it is; for another version, "
            "produce the storyboard again (or a new storyboard)",
            code="finished",
        )
    if statuses - {AssetStatus.REJECTED}:
        raise Conflict(
            f"this production's video waits for your review; reject it before {before}",
            code="busy",
        )


def _scene_clips(
    session: Session, production: Production, images: list[Asset]
) -> tuple[list[Asset], list[int]]:
    """The clips the video plays, and the render's ``scene_clips``: which clip each scene
    uses (1 = the first), or 0 for its picture."""
    if takes.scenes_in_progress(session, production):
        raise Conflict("clips are still being made, or wait for your review", code="not_ready")
    made = takes.scene_clips(session, production)
    clips: list[Asset] = []
    numbers: list[int] = []
    for scene, picture in enumerate(images, start=1):
        clip = takes.chosen_clip(session, production, scene, picture, made.get(scene, []))
        if clip is not None:
            clips.append(clip)
        numbers.append(len(clips) if clip is not None else 0)
    return clips, numbers


def render(
    session: Session, runtime: Runtime, actor: Actor, production_id: str, data: RenderRequest
) -> Production:
    """Create the video job from the production's approved narration, images and clips."""
    production = get_production(session, production_id)
    if production.status != ProductionStatus.ACTIVE:
        raise Conflict("this production was replaced by a newer one", code="superseded")
    project = get_project(session, production.project_id)
    storyboard = get_storyboard(session, production.storyboard_id)
    check_current(session, storyboard)
    refuse_if_rendered(session, production, "rendering again")

    narration_files = approved_outputs(
        session, session.get(Job, production.narration_job_id), "narration"
    )
    by_role = {asset.role: asset for asset in narration_files}
    if "narration" not in by_role or "timings" not in by_role:
        raise Conflict("the narration job did not produce narration and timings", code="not_ready")
    for job_id in production.image_job_ids:
        approved_outputs(session, session.get(Job, job_id), "image")
    by_scene = takes.scene_takes(session, production, storyboard)
    images: list[Asset] = []
    for scene, assets in by_scene.items():
        picked = takes.chosen_take(production, scene, assets)
        if picked is None:
            raise Conflict(f"scene {scene} has no approved image", code="not_ready")
        images.append(picked)

    animated = bool(production.settings.get("animated"))
    picture_role = "backgrounds" if animated else "images"
    inputs = [JobInputIn(role=picture_role, asset_id=image.id) for image in images]
    scene_cast: list[list[dict[str, Any]]] = []
    if animated:
        scene_cast, pictures = _scene_cast(production, storyboard)
        inputs += [JobInputIn(role="characters", asset_id=asset_id) for asset_id in pictures]
    clips, scene_clips = ([], []) if animated else _scene_clips(session, production, images)
    inputs += [JobInputIn(role=SCENE_CLIP_ROLE, asset_id=clip.id) for clip in clips]
    inputs += [
        JobInputIn(role=role, asset_id=by_role[role].id) for role in ("narration", "timings")
    ]
    if "captions" in by_role:
        inputs.append(JobInputIn(role="captions", asset_id=by_role["captions"].id))
    music_id = production.settings.get("music_asset_id")
    music = _music_asset(session, project.id, music_id) if music_id else None
    if music is not None:
        inputs.append(JobInputIn(role="music", asset_id=music.id))

    profile = project.channel.profile or {}
    seconds = float(by_role["narration"].meta.get("duration_seconds") or 0)
    longest = LONGEST_EPISODE_SECONDS if animated else LONGEST_VIDEO_SECONDS
    parameters: dict[str, Any] = {
        "scene_words": [int(scene["words"]) for scene in storyboard.scenes],
        "max_duration_seconds": min(longest, max(5, math.ceil(seconds + 2))),
    }
    if animated:
        parameters["scene_cast"] = scene_cast
        parameters["aspect"] = production.settings.get("aspect", "landscape")
    if clips:
        parameters["scene_clips"] = scene_clips
    motion = data.motion or profile.get("motion")
    if motion in ("ken_burns", "still"):
        parameters["motion"] = motion
    # Style (render v3): the request, else the channel profile, else the workflow default.
    parameters["scene_motions"] = [str(scene.get("motion", "auto")) for scene in storyboard.scenes]
    requested = data.model_dump(exclude_none=True)
    for key in STYLE_KEYS:
        value = requested.get(key, profile.get(key))
        if value is not None:
            parameters[key] = value
    volume = data.music_volume_db
    if volume is None:
        volume = profile.get("music_volume_db")
    if isinstance(volume, int | float) and not isinstance(volume, bool) and music is not None:
        parameters["music_volume_db"] = volume
    job = create_job(
        session,
        runtime,
        actor,
        JobCreate(
            project_id=project.id,
            workflow_id=EPISODE_WORKFLOW if animated else RENDER_WORKFLOW,
            title=f"{'Episode' if animated else 'Video'} (storyboard v{storyboard.version})",
            parameters=parameters,
            inputs=inputs,
        ),
    )
    production.render_job_id = job.id
    audit.record(
        session,
        actor,
        "production.render",
        "project",
        project.id,
        {"production_id": production.id, "job_id": job.id},
    )
    return production


def _outputs_of(session: Session, job_id: str, role: str) -> list[Asset]:
    return list(session.scalars(select(Asset).where(Asset.job_id == job_id, Asset.role == role)))


def production_for_job(session: Session, job_id: str) -> Production | None:
    """The production whose render made this job, if any."""
    return session.scalar(select(Production).where(Production.render_job_id == job_id))


# -- where it stands -------------------------------------------------------------------------


def stage_of(session: Session, production: Production) -> tuple[str, str]:
    """A short status for the dashboard and the CLI, worked out from the jobs and files."""
    if production.status == ProductionStatus.SUPERSEDED:
        return "superseded", "replaced by a newer production"
    if production.render_job_id:
        job = session.get(Job, production.render_job_id)
        if job is not None and not takes.clips_newer_than(session, production, job):
            return _render_stage(session, job)
    jobs = [
        job
        for job_id in [production.narration_job_id, *production.image_job_ids]
        if job_id and (job := session.get(Job, job_id)) is not None
    ]
    blocked = [job for job in jobs if job.status == JobStatus.BLOCKED_BY_POLICY]
    if blocked:
        return (
            "blocked",
            f"{len(blocked)} job(s) refused: {refusal(blocked)}. "
            "Put that right, then produce again",
        )
    stopped = [job for job in jobs if job.status in (JobStatus.FAILED, JobStatus.CANCELLED)]
    if stopped:
        return "failed", f"{len(stopped)} job(s) failed or were cancelled: produce again"
    waiting = [job for job in jobs if job.status == JobStatus.AWAITING_APPROVAL]
    if waiting:
        return "awaiting_approval", f"{len(waiting)} job(s) wait for your approval"
    if any(job.status != JobStatus.COMPLETED for job in jobs):
        return "generating", "narration and images are being made"
    files = list(session.scalars(select(Asset).where(Asset.job_id.in_([job.id for job in jobs]))))
    if any(f.status == AssetStatus.PENDING_REVIEW for f in files):
        return "results_review", "review the narration and the images"
    if any(f.status == AssetStatus.REJECTED for f in files):
        return "results_rejected", "some results were rejected: produce again"
    clips = takes.clip_stage(session, production)
    if clips is not None:
        return clips
    return "ready_to_render", _ready_message(session, production)


def _ready_message(session: Session, production: Production) -> str:
    if not takes.clip_jobs(production):
        return "narration and images are approved: render the video"
    storyboard = get_storyboard(session, production.storyboard_id)
    clips = takes.scene_clips(session, production)
    moving = sum(
        takes.chosen_clip(
            session,
            production,
            scene,
            takes.chosen_take(production, scene, pictures),
            clips.get(scene, []),
        )
        is not None
        for scene, pictures in takes.scene_takes(session, production, storyboard).items()
    )
    total = len(storyboard.scenes)
    if moving == total:
        return "every scene moves: render the video"
    return (
        f"{moving} of {total} scenes move, the others show their pictures: bring more to life, "
        "or render the video"
    )


def _render_stage(session: Session, job: Job) -> tuple[str, str]:
    if job.status == JobStatus.AWAITING_APPROVAL:
        return "render_approval", "the render waits for your approval"
    if job.status in ACTIVE:
        return "rendering", job.progress_message or "the video is being rendered"
    if job.status == JobStatus.BLOCKED_BY_POLICY:
        return "render_failed", f"the render was refused: {refusal([job])}"
    if job.status != JobStatus.COMPLETED:
        return "render_failed", f"the render {job.status}: {job.error_message or job.cancel_reason}"
    videos = _outputs_of(session, job.id, FINISHED_VIDEO_ROLE)
    if any(v.status == AssetStatus.APPROVED for v in videos):
        return "done", "the video is approved"
    if any(v.status == AssetStatus.PENDING_REVIEW for v in videos):
        return "video_review", "the video waits for your editorial review"
    return "video_rejected", "the video was rejected: render again or produce again"


def production_out(session: Session, production: Production) -> ProductionOut:
    stage, message = stage_of(session, production)
    return ProductionOut(
        id=production.id,
        project_id=production.project_id,
        storyboard_id=production.storyboard_id,
        status=ProductionStatus(production.status),
        image_source=ImageSource(production.image_source),
        settings=production.settings,
        narration_job_id=production.narration_job_id,
        image_job_ids=list(production.image_job_ids),
        clip_job_ids=[job_id for job_id, _ in takes.clip_jobs(production)],
        render_job_id=production.render_job_id,
        created_by=production.created_by,
        created_at=production.created_at,
        updated_at=production.updated_at,
        stage=stage,
        stage_message=message,
    )
