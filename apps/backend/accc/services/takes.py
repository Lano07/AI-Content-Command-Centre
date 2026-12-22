"""What a production made for each scene, and which of it the video uses.

Every scene has one or more *takes* (pictures). A picture can also become a *clip*: a few
seconds of video made from it (moving scenes, ADR-037). The video uses, per scene, the
chosen take, or the clip made from that take when there is one. Choosing another take drops
the old clip with it, so a clip never shows a picture that was not chosen.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import Asset, Job, Production, Storyboard
from accc.domain.actors import Actor
from accc.domain.enums import AssetStatus, ImageSource, JobStatus, ProductionStatus
from accc.domain.files import SCENE_CLIP_ROLE
from accc.domain.job_states import ACTIVE
from accc.domain.writing import SCENES_PER_IMAGE_JOB, chunks
from accc.schemas.pipeline import SceneClipOut, SceneTakesOut, TakeChoices, TakeOut
from accc.services import audit
from accc.services.errors import Conflict, Invalid
from accc.services.jobs import refusal
from accc.services.storyboards import get_storyboard

# -- pictures --------------------------------------------------------------------------------


def _job_scenes(production: Production, storyboard: Storyboard) -> list[list[int]]:
    stored = production.settings.get("job_scenes")
    if stored:
        return [list(map(int, numbers)) for numbers in stored]
    numbers = list(range(1, len(storyboard.scenes) + 1))
    if production.image_source == ImageSource.PLACEHOLDER:
        return [[n] for n in numbers]
    return chunks(numbers, SCENES_PER_IMAGE_JOB)


def _made_by(session: Session, job_id: str, scenes: list[int]) -> list[tuple[int, Asset]]:
    """A job's files with the storyboard scene each belongs to (jobs count their own scenes)."""
    found = []
    for asset in session.scalars(select(Asset).where(Asset.job_id == job_id)):
        local = int((asset.meta or {}).get("scene", 1))
        if 1 <= local <= len(scenes):
            found.append((scenes[local - 1], asset))
    return found


def scene_takes(
    session: Session, production: Production, storyboard: Storyboard
) -> dict[int, list[Asset]]:
    """Every image the production made, by storyboard scene number, first take first."""
    by_scene: dict[int, list[Asset]] = {n: [] for n in range(1, len(storyboard.scenes) + 1)}
    for job_id, numbers in zip(
        production.image_job_ids, _job_scenes(production, storyboard), strict=False
    ):
        for scene, asset in _made_by(session, job_id, numbers):
            if asset.kind == "image" and scene in by_scene:
                by_scene[scene].append(asset)
    for assets in by_scene.values():
        assets.sort(key=lambda a: (int((a.meta or {}).get("take", 1)), a.filename))
    return by_scene


def chosen_take(production: Production, scene: int, assets: list[Asset]) -> Asset | None:
    """The take the video uses: the chosen one if approved, else the first approved take."""
    approved = [asset for asset in assets if asset.status == AssetStatus.APPROVED]
    choice = (production.settings.get("choices") or {}).get(str(scene))
    for asset in approved:
        if asset.id == choice:
            return asset
    return approved[0] if approved else None


# -- clips -----------------------------------------------------------------------------------


def clip_jobs(production: Production) -> list[tuple[str, list[int]]]:
    """The production's clip jobs, oldest first, with the scenes each one brings to life."""
    return [
        (str(entry["job_id"]), [int(n) for n in entry["scenes"]])
        for entry in production.settings.get("clip_jobs") or []
    ]


def picture_of(session: Session, clip: Asset) -> str | None:
    """The picture a clip was made from: the clip job's input for that scene."""
    job = session.get(Job, clip.job_id) if clip.job_id else None
    pictures = [i["asset_id"] for i in (job.inputs if job else []) if i["role"] == "pictures"]
    local = int((clip.meta or {}).get("scene", 1))
    return pictures[local - 1] if 1 <= local <= len(pictures) else None


def scene_clips(session: Session, production: Production) -> dict[int, list[Asset]]:
    """Every clip the production made, by storyboard scene number, newest first."""
    by_scene: dict[int, list[Asset]] = {}
    for job_id, scenes in reversed(clip_jobs(production)):
        for scene, asset in _made_by(session, job_id, scenes):
            if asset.role == SCENE_CLIP_ROLE:
                by_scene.setdefault(scene, []).append(asset)
    return by_scene


def wants_picture(production: Production, scene: int) -> bool:
    """The operator chose the still picture for this scene, whatever clips it has."""
    choices = production.settings.get("clip_choices") or {}
    return str(scene) in choices and choices[str(scene)] is None


def chosen_clip(
    session: Session, production: Production, scene: int, picture: Asset | None, clips: list[Asset]
) -> Asset | None:
    """The clip that plays instead of the scene's picture, if any: the one chosen for the
    scene, else the newest approved clip made from the picture the scene uses."""
    choices = production.settings.get("clip_choices") or {}
    approved = [clip for clip in clips if clip.status == AssetStatus.APPROVED]
    if str(scene) in choices:
        wanted = choices[str(scene)]  # None: the operator wants the still picture
        return next((clip for clip in approved if clip.id == wanted), None)
    if picture is None:
        return None
    return next((clip for clip in approved if picture_of(session, clip) == picture.id), None)


def scenes_in_progress(session: Session, production: Production) -> set[int]:
    """Scenes whose clip is being made, or waits for the operator's approval or review."""
    busy: set[int] = set()
    for job_id, scenes in clip_jobs(production):
        job = session.get(Job, job_id)
        if job is None:
            continue
        if job.status in ACTIVE:
            busy.update(scenes)
            continue
        busy.update(
            scene
            for scene, asset in _made_by(session, job_id, scenes)
            if asset.role == SCENE_CLIP_ROLE and asset.status == AssetStatus.PENDING_REVIEW
        )
    return busy


def clips_newer_than(session: Session, production: Production, job: Job) -> bool:
    """Whether clips were asked for after ``job`` (the production's last render)."""
    jobs = (session.get(Job, job_id) for job_id, _ in clip_jobs(production))
    return any(clip.created_at > job.created_at for clip in jobs if clip is not None)


def clip_stage(session: Session, production: Production) -> tuple[str, str] | None:
    """How far the clips are; None when nothing about them needs doing."""
    entries = [
        (job, scenes)
        for job_id, scenes in clip_jobs(production)
        if (job := session.get(Job, job_id)) is not None
    ]
    if not entries:
        if production.settings.get("moving_scenes"):
            return (
                "ready_to_animate",
                "narration and images are approved: choose the takes, then bring the scenes to "
                "life (or render with the still pictures)",
            )
        return None
    waiting = [job for job, _ in entries if job.status == JobStatus.AWAITING_APPROVAL]
    if waiting:
        return "clips_approval", f"{len(waiting)} clip job(s) wait for your approval"
    if any(job.status in ACTIVE for job, _ in entries):
        return "animating", "the scenes are being brought to life"
    if scenes_in_progress(session, production):
        return "clips_review", "watch the clips, then approve or reject them"
    # What happened to each scene's last clip job, unless the scene has a clip anyway.
    last = {scene: job for job, scenes in entries for scene in scenes}
    clips = scene_clips(session, production)
    stopped = sorted(
        scene
        for scene, job in last.items()
        if job.status != JobStatus.COMPLETED
        and not wants_picture(production, scene)
        and not any(clip.status == AssetStatus.APPROVED for clip in clips.get(scene, []))
    )
    if stopped:
        listed = ", ".join(map(str, stopped))
        jobs = [last[scene] for scene in stopped]
        if all(job.status == JobStatus.BLOCKED_BY_POLICY for job in jobs):
            return (
                "clips_failed",
                f"no clip was made for scene(s) {listed}: {refusal(jobs)}. Put that right and "
                "bring them to life again, or render the video with their pictures",
            )
        return (
            "clips_failed",
            f"no clip was made for scene(s) {listed}: bring them to life again, or render the "
            "video with their pictures",
        )
    return None


# -- seeing and choosing ---------------------------------------------------------------------


def _content_url(asset: Asset) -> str:
    return f"/api/assets/{asset.id}/content"


def takes_out(session: Session, production: Production) -> list[SceneTakesOut]:
    storyboard = get_storyboard(session, production.storyboard_id)
    clips = scene_clips(session, production)
    busy = scenes_in_progress(session, production)
    result = []
    for scene, assets in scene_takes(session, production, storyboard).items():
        picked = chosen_take(production, scene, assets)
        moving = clips.get(scene, [])
        playing = chosen_clip(session, production, scene, picked, moving)
        details: dict[str, Any] = storyboard.scenes[scene - 1]
        result.append(
            SceneTakesOut(
                scene=scene,
                visual=str(details.get("visual", "")),
                action=str(details.get("action", "")),
                chosen=picked.id if picked else None,
                takes=[
                    TakeOut(
                        asset_id=asset.id,
                        take=int((asset.meta or {}).get("take", 1)),
                        seed=(asset.meta or {}).get("seed"),
                        status=asset.status,
                        content_url=_content_url(asset),
                    )
                    for asset in assets
                ],
                chosen_clip=playing.id if playing else None,
                clips=[
                    SceneClipOut(
                        asset_id=clip.id,
                        picture_asset_id=picture_of(session, clip),
                        action=str((clip.meta or {}).get("action", "")),
                        seconds=float((clip.meta or {}).get("duration_seconds") or 0),
                        seed=(clip.meta or {}).get("seed"),
                        status=clip.status,
                        content_url=_content_url(clip),
                    )
                    for clip in moving
                ],
                clip_on_its_way=scene in busy,
            )
        )
    return result


def choose_takes(
    session: Session, actor: Actor, production: Production, data: TakeChoices
) -> Production:
    """Choose which approved take each scene uses, and whether its clip plays."""
    if production.status != ProductionStatus.ACTIVE:
        raise Conflict("this production was replaced by a newer one", code="superseded")
    storyboard = get_storyboard(session, production.storyboard_id)
    by_scene = scene_takes(session, production, storyboard)
    clips = scene_clips(session, production)
    choices = dict(production.settings.get("choices") or {})
    clip_choices = dict(production.settings.get("clip_choices") or {})

    def number(key: str) -> int:
        scene = int(key) if key.isdigit() else 0
        if scene not in by_scene:
            raise Invalid(f"there is no scene {key!r} in this storyboard", code="invalid_choice")
        return scene

    def approved(scene: int, asset_id: str, candidates: list[Asset], what: str) -> Asset:
        match = [a for a in candidates if a.id == asset_id]
        if not match or match[0].status != AssetStatus.APPROVED:
            raise Invalid(
                f"{asset_id} is not an approved {what} of scene {scene}", code="invalid_choice"
            )
        return match[0]

    for key, asset_id in data.choices.items():
        scene = number(key)
        approved(scene, asset_id, by_scene[scene], "take")
        if choices.get(str(scene)) != asset_id:
            clip_choices.pop(str(scene), None)  # another picture: its own clip plays, if any
        choices[str(scene)] = asset_id
    production.settings = {**production.settings, "choices": choices}
    for key, clip_id in data.clips.items():
        scene = number(key)
        if clip_id is not None:
            clip = approved(scene, clip_id, clips.get(scene, []), "clip")
            picture = chosen_take(production, scene, by_scene[scene])
            if picture is None or picture_of(session, clip) != picture.id:
                raise Invalid(
                    f"that clip was made from another picture of scene {scene}: choose that take "
                    "too",
                    code="invalid_choice",
                )
        clip_choices[str(scene)] = clip_id
    production.settings = {**production.settings, "clip_choices": clip_choices}
    audit.record(
        session,
        actor,
        "production.takes",
        "project",
        production.project_id,
        {"production_id": production.id, "choices": data.choices, "clips": data.clips},
    )
    return production
