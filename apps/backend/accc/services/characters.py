"""Characters: a channel's recurring cast, in versions the operator approves (ADR-034).

A character looks the same in every episode because its pictures are reused, not redrawn.
SDXL draws the character once, in a few poses side by side (a pose sheet, on Kaggle);
the poses are cut out of the plain background; a version names the approved cut-outs,
with the character's look, colours, voice, personality and relationships. Episodes copy
those cut-outs in and place them over each scene's background.

Each character has a design project (format ``character``) where its pose sheets are
drawn, so the jobs and files follow the usual rules: approval, review, audit.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.config import Settings
from accc.database.models import Approval, Asset, Character, CharacterVersion, Job, Project
from accc.domain.actors import SYSTEM, Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import (
    ApprovalAction,
    ApprovalStatus,
    AssetStatus,
    CharacterStatus,
    CheckSeverity,
    DraftStatus,
    ProjectFormat,
    ProjectStatus,
)
from accc.ids import new_id
from accc.schemas.characters import (
    CharacterCreate,
    CharacterOut,
    CharacterUpdate,
    CharacterVersionCreate,
    CharacterVersionOut,
    PoseSheetRequest,
)
from accc.schemas.core import JobCreate
from accc.services import audit, storage
from accc.services.approvals import create_approval
from accc.services.channels import get_channel, slugify
from accc.services.errors import Conflict, Forbidden, Invalid, NotFound
from accc.services.jobs import create_job
from accc.services.runtime import Runtime

POSE_SHEET_WORKFLOW = "image.character-sheet"
#: The look of a pose sheet when neither the request nor the channel profile names one.
DEFAULT_CHARACTER_STYLE = (
    "children's picture book illustration, flat bright colours, thick clean dark outlines, "
    "simple shapes, friendly"
)


# -- reading ---------------------------------------------------------------------------------


def list_characters(
    session: Session, *, channel_id: str | None = None, status: str | None = None
) -> list[Character]:
    query = select(Character).order_by(Character.name, Character.id)
    if channel_id:
        query = query.where(Character.channel_id == channel_id)
    if status:
        query = query.where(Character.status == status)
    return list(session.scalars(query))


def get_character(session: Session, character_id: str) -> Character:
    character = session.get(Character, character_id)
    if character is None:
        raise NotFound(f"character '{character_id}' not found")
    return character


def versions_of(session: Session, character_id: str) -> list[CharacterVersion]:
    return list(
        session.scalars(
            select(CharacterVersion)
            .where(CharacterVersion.character_id == character_id)
            .order_by(CharacterVersion.version.desc())
        )
    )


def current_version(session: Session, character_id: str) -> CharacterVersion | None:
    """The newest approved version: what new storyboards use."""
    return session.scalar(
        select(CharacterVersion)
        .where(
            CharacterVersion.character_id == character_id,
            CharacterVersion.status == DraftStatus.APPROVED,
        )
        .order_by(CharacterVersion.version.desc())
        .limit(1)
    )


def version_by_number(session: Session, character_id: str, version: int) -> CharacterVersion:
    found = session.scalar(
        select(CharacterVersion).where(
            CharacterVersion.character_id == character_id, CharacterVersion.version == version
        )
    )
    if found is None:
        raise NotFound(f"character '{character_id}' has no version {version}")
    return found


def character_out(session: Session, character: Character) -> CharacterOut:
    versions = versions_of(session, character.id)
    current = next((v for v in versions if v.status == DraftStatus.APPROVED), None)
    return CharacterOut(
        id=character.id,
        channel_id=character.channel_id,
        name=character.name,
        slug=character.slug,
        design_project_id=character.design_project_id,
        status=CharacterStatus(character.status),
        created_by=character.created_by,
        created_at=character.created_at,
        updated_at=character.updated_at,
        current_version=current.version if current else None,
        versions=[CharacterVersionOut.model_validate(v) for v in versions],
    )


# -- creating ----------------------------------------------------------------------------------


def create_character(session: Session, actor: Actor, data: CharacterCreate) -> Character:
    """A new character, with the design project its pose sheets are drawn in."""
    channel = get_channel(session, data.channel_id)
    if channel.archived_at is not None:
        raise Invalid(f"channel '{channel.name}' is archived")
    slug = slugify(data.name)
    clash = session.scalar(
        select(Character).where(Character.channel_id == channel.id, Character.slug == slug)
    )
    if clash is not None:
        raise Conflict(
            f"channel '{channel.name}' already has a character called '{clash.name}'",
            code="character_exists",
            character_id=clash.id,
        )
    project = Project(
        id=new_id("prj"),
        channel_id=channel.id,
        title=f"Character: {data.name}"[:200],
        format=ProjectFormat.CHARACTER,
        status=ProjectStatus.DRAFT,
        brief=data.description,
        created_by=actor.label,
    )
    character = Character(
        id=new_id("chr"),
        channel_id=channel.id,
        name=data.name,
        slug=slug,
        design_project_id=project.id,
        status=CharacterStatus.ACTIVE,
        created_by=actor.label,
    )
    session.add(project)
    session.flush()  # the project first: the character refers to it
    session.add(character)
    audit.record(
        session,
        actor,
        "character.created",
        "character",
        character.id,
        {"name": data.name, "channel_id": channel.id, "design_project_id": project.id},
    )
    session.flush()
    return character


def update_character(
    session: Session, actor: Actor, character_id: str, data: CharacterUpdate
) -> Character:
    """Retire a character (or bring it back). Only the operator decides who is in the cast."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator retires characters", code="operator_only")
    character = get_character(session, character_id)
    if character.status != data.status:
        character.status = data.status
        audit.record(session, actor, f"character.{data.status}", "character", character.id)
    session.flush()
    return character


def draw_poses(
    session: Session, runtime: Runtime, actor: Actor, character_id: str, data: PoseSheetRequest
) -> Job:
    """Ask for a pose sheet: SDXL draws the character in a few poses, then they are cut out."""
    character = _active(session, character_id)
    latest = next(iter(versions_of(session, character.id)), None)
    project = session.get(Project, character.design_project_id)
    description = data.description or (latest.description if latest else None)
    description = description or (project.brief if project else "")
    if not description:
        raise Invalid("describe what the character looks like first", code="no_description")
    colours = [str(c.get("name")) for c in (latest.palette if latest else []) if c.get("name")]
    if colours:
        description = f"{description}. Colours: {', '.join(colours)}"
    profile = character_channel_profile(session, character)
    style = data.style or str(profile.get("character_style") or DEFAULT_CHARACTER_STYLE)
    parameters: dict[str, Any] = {
        "character": description[:1000],
        "poses": [pose.strip() for pose in data.poses],
        "style": style[:300],
        "takes": data.takes,
    }
    if data.seed is not None:
        parameters["seed"] = data.seed
    return create_job(
        session,
        runtime,
        actor,
        JobCreate(
            project_id=character.design_project_id,
            workflow_id=POSE_SHEET_WORKFLOW,
            title=f"Pose sheet: {character.name}"[:200],
            parameters=parameters,
        ),
    )


def create_version(
    session: Session,
    runtime: Runtime,
    actor: Actor,
    character_id: str,
    data: CharacterVersionCreate,
) -> CharacterVersion:
    """A new version: the look, colours, voice and the approved cut-outs it uses."""
    character = _active(session, character_id)
    poses = _check_poses(session, character, data)
    relationships = _check_relationships(session, character, data)
    number = (
        session.scalar(
            select(func.max(CharacterVersion.version)).where(
                CharacterVersion.character_id == character.id
            )
        )
        or 0
    ) + 1
    version = CharacterVersion(
        id=new_id("chv"),
        character_id=character.id,
        version=number,
        description=data.description,
        personality=data.personality,
        palette=[c.model_dump() for c in data.palette],
        voice=data.voice.model_dump(),
        relationships=relationships,
        poses=poses,
        notes=data.notes,
        checks=_checks(session, character, data),
        status=DraftStatus.PENDING_APPROVAL,
        created_by=actor.label,
    )
    session.add(version)
    _supersede_pending(session, character.id, version.id)
    if runtime.approval_policy.requires(ApprovalAction.APPROVE_CHARACTER):
        approval = create_approval(
            session,
            action=ApprovalAction.APPROVE_CHARACTER,
            subject_type="character_version",
            subject_id=version.id,
            project_id=character.design_project_id,
            title=f"Character: {character.name} v{number}",
            summary=data.description[:300],
            details=_approval_details(session, character, version),
            requested_by=actor.label,
        )
        version.approval_id = approval.id
    else:
        version.status = DraftStatus.APPROVED
        version.decided_at = timeutil.utcnow()
        audit.record(
            session,
            SYSTEM,
            "character_version.approved",
            "character_version",
            version.id,
            {"reason": "approval policy: approve_character is switched off"},
        )
    audit.record(
        session,
        actor,
        "character_version.created",
        "character",
        character.id,
        {"version": number, "version_id": version.id, "poses": len(poses)},
    )
    session.flush()
    return version


def decide_character(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    version = session.get(CharacterVersion, approval.subject_id)
    if version is None or version.status != DraftStatus.PENDING_APPROVAL:
        status = version.status if version else "missing"
        raise Conflict(f"the character version is not waiting for review (status: {status})")
    version.status = DraftStatus.APPROVED if approved else DraftStatus.REJECTED
    version.decided_at = timeutil.utcnow()


def character_channel_profile(session: Session, character: Character) -> dict[str, Any]:
    return get_channel(session, character.channel_id).profile or {}


def _active(session: Session, character_id: str) -> Character:
    character = get_character(session, character_id)
    if character.status != CharacterStatus.ACTIVE:
        raise Invalid(f"'{character.name}' is retired", code="character_retired")
    return character


def _check_poses(
    session: Session, character: Character, data: CharacterVersionCreate
) -> list[dict[str, str]]:
    names = [pose.name for pose in data.poses]
    if len(set(names)) != len(names):
        raise Invalid("each pose needs its own name", code="duplicate_pose")
    poses = []
    for pose in data.poses:
        asset = session.get(Asset, pose.asset_id)
        problem = None
        if asset is None:
            problem = "does not exist"
        elif asset.project_id != character.design_project_id:
            problem = "is not from this character's design project"
        elif asset.role != "character" or asset.media_type != "image/png":
            problem = "is not a cut-out (role 'character', PNG)"
        elif asset.status != AssetStatus.APPROVED:
            problem = f"is not approved ({asset.status})"
        if problem:
            raise Invalid(
                f"pose '{pose.name}': file {pose.asset_id} {problem}", code="invalid_pose"
            )
        poses.append({"name": pose.name, "asset_id": pose.asset_id})
    return poses


def _check_relationships(
    session: Session, character: Character, data: CharacterVersionCreate
) -> list[dict[str, str]]:
    kept: list[dict[str, str]] = []
    for item in data.relationships:
        other = session.get(Character, item.character_id)
        if other is None or other.channel_id != character.channel_id:
            raise Invalid(
                f"relationship: {item.character_id} is not a character of this channel",
                code="invalid_relationship",
            )
        if other.id == character.id:
            raise Invalid("a character cannot be related to itself", code="invalid_relationship")
        if all(k["character_id"] != other.id for k in kept):
            kept.append({"character_id": other.id, "relation": item.relation})
    return kept


def _checks(
    session: Session, character: Character, data: CharacterVersionCreate
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if len(data.poses) == 1:
        checks.append(
            _notice("one_pose", "Only one pose: the character looks the same in every scene.")
        )
    if not data.palette:
        checks.append(
            _notice(
                "no_palette", "No colour palette: name the main colours so every sheet matches."
            )
        )
    if not data.personality.strip():
        checks.append(_notice("no_personality", "No personality: writers need it for dialogue."))
    for other in list_characters(session, channel_id=character.channel_id, status="active"):
        if other.id == character.id:
            continue
        theirs = current_version(session, other.id)
        if theirs is not None and (theirs.voice or {}).get("voice") == data.voice.voice:
            checks.append(
                {
                    "code": "same_voice",
                    "severity": CheckSeverity.WARNING,
                    "message": f"Same voice as {other.name}: viewers may mix them up.",
                }
            )
    return checks


def _notice(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "severity": CheckSeverity.NOTICE, "message": message}


def _supersede_pending(session: Session, character_id: str, replaced_by: str) -> None:
    now = timeutil.utcnow()
    for older in session.scalars(
        select(CharacterVersion).where(
            CharacterVersion.character_id == character_id,
            CharacterVersion.status == DraftStatus.PENDING_APPROVAL,
            CharacterVersion.id != replaced_by,
        )
    ):
        older.status = DraftStatus.SUPERSEDED
        older.decided_at = now
        approval = session.get(Approval, older.approval_id) if older.approval_id else None
        if approval is not None and approval.status == ApprovalStatus.PENDING:
            approval.status = ApprovalStatus.CANCELLED
            approval.decided_by = SYSTEM.label
            approval.decided_at = now
            approval.decision_note = f"superseded by {replaced_by}"


def _approval_details(
    session: Session, character: Character, version: CharacterVersion
) -> dict[str, Any]:
    names = {c.id: c.name for c in list_characters(session, channel_id=character.channel_id)}
    poses = []
    for pose in version.poses:
        asset = session.get(Asset, pose["asset_id"])
        poses.append(
            {
                "name": pose["name"],
                "id": pose["asset_id"],
                "filename": asset.filename if asset else "",
                "media_type": asset.media_type if asset else "image/png",
                "size_bytes": asset.size_bytes if asset else 0,
            }
        )
    return {
        "character_id": character.id,
        "name": character.name,
        "version": version.version,
        "description": version.description,
        "personality": version.personality,
        "palette": version.palette,
        "voice": version.voice,
        "relationships": [
            {**r, "name": names.get(r["character_id"], r["character_id"])}
            for r in version.relationships
        ],
        "poses": poses,
        "checks": version.checks,
        "notes": version.notes,
    }


# -- episodes ----------------------------------------------------------------------------------


def resolve_cast(session: Session, project: Project, scenes: Sequence[Any]) -> list[dict[str, Any]]:
    """Check each scene's speaker and cast against the channel's characters.

    Returns, per scene, ``{"speaker", "speaker_name", "speaker_version", "cast"}``. Each
    character's newest approved version is used, and recorded, so the storyboard keeps
    meaning the same thing after a later version.
    """
    found: dict[str, tuple[Character, CharacterVersion]] = {}

    def lookup(character_id: str, number: int) -> tuple[Character, CharacterVersion]:
        if character_id in found:
            return found[character_id]
        character = session.get(Character, character_id)
        if character is None or character.channel_id != project.channel_id:
            raise Invalid(
                f"scene {number}: {character_id} is not a character of this channel",
                code="invalid_cast",
            )
        if character.status != CharacterStatus.ACTIVE:
            raise Invalid(f"scene {number}: {character.name} is retired", code="invalid_cast")
        version = current_version(session, character.id)
        if version is None:
            raise Invalid(
                f"scene {number}: {character.name} has no approved version yet",
                code="character_not_approved",
            )
        found[character_id] = (character, version)
        return character, version

    resolved = []
    for number, scene in enumerate(scenes, start=1):
        entry: dict[str, Any] = {"speaker": None, "speaker_name": None, "speaker_version": None}
        if scene.speaker:
            character, version = lookup(scene.speaker, number)
            entry.update(
                speaker=character.id, speaker_name=character.name, speaker_version=version.version
            )
        cast: list[dict[str, Any]] = []
        for item in scene.cast:
            character, version = lookup(item.character_id, number)
            poses = [pose["name"] for pose in version.poses]
            if item.pose not in poses:
                raise Invalid(
                    f"scene {number}: {character.name} has no pose '{item.pose}' "
                    f"(poses: {', '.join(poses)})",
                    code="invalid_cast",
                )
            if any(c["position"] == item.position for c in cast):
                raise Invalid(
                    f"scene {number}: two characters stand {item.position}", code="invalid_cast"
                )
            if any(c["character_id"] == character.id for c in cast):
                raise Invalid(
                    f"scene {number}: {character.name} appears twice", code="invalid_cast"
                )
            cast.append(
                {
                    "character_id": character.id,
                    "character": character.name,
                    "version": version.version,
                    "pose": item.pose,
                    "position": item.position,
                    "enter": item.enter,
                    "scale": item.scale,
                    "flip": item.flip,
                }
            )
        entry["cast"] = cast
        resolved.append(entry)
    return resolved


def cast_into_project(
    session: Session, settings: Settings, actor: Actor, project: Project, version: CharacterVersion
) -> dict[str, Asset]:
    """Copy a version's cut-outs into an episode as approved files: {pose name: asset}.

    Job inputs must be approved files of the same project, so the character's pictures
    join the episode the way music does. A file copied before is reused, not copied again.
    """
    character = get_character(session, version.character_id)
    existing = {
        (a.meta or {}).get("source_asset_id"): a
        for a in session.scalars(
            select(Asset).where(Asset.project_id == project.id, Asset.role == "character")
        )
    }
    cast: dict[str, Asset] = {}
    now = timeutil.utcnow()
    for pose in version.poses:
        if pose["asset_id"] in existing:
            cast[pose["name"]] = existing[pose["asset_id"]]
            continue
        source = session.get(Asset, pose["asset_id"])
        if source is None:
            raise Conflict(f"{character.name}'s pose '{pose['name']}' has no file any more")
        asset_id = new_id("ast")
        target = settings.media_path / project.id / "characters" / asset_id / source.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(storage.resolve_media(settings, source.stored_path), target)
        asset = Asset(
            id=asset_id,
            project_id=project.id,
            job_id=None,
            kind="image",
            role="character",
            status=AssetStatus.APPROVED,
            filename=source.filename,
            stored_path=target.relative_to(settings.media_path).as_posix(),
            media_type=source.media_type,
            size_bytes=source.size_bytes,
            sha256=source.sha256,
            meta={
                "character_id": character.id,
                "character": character.name,
                "character_version": version.version,
                "pose": pose["name"],
                "source_asset_id": source.id,
            },
            decided_at=now,
        )
        session.add(asset)
        cast[pose["name"]] = asset
    audit.record(
        session,
        actor,
        "character.cast",
        "project",
        project.id,
        {"character_id": character.id, "version": version.version, "poses": sorted(cast)},
    )
    return cast
