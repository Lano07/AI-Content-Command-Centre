"""Script versions: the words a Short says (ADR-025, ADR-026).

Claude Code writes scripts through the CLI (it runs on the operator's subscription; the
command centre never calls an AI service). Each version is checked for length and for
repetition of earlier scripts, then waits for the operator's review.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc.database.models import Approval, Project, Script
from accc.domain.actors import Actor
from accc.domain.enums import ApprovalAction, CheckSeverity, DraftStatus, ProjectFormat
from accc.domain.originality import EarlierScript, Finding, check_originality
from accc.domain.writing import estimate_seconds, spoken_words
from accc.ids import new_id
from accc.schemas.pipeline import ScriptCreate
from accc.services import audit, drafts
from accc.services.errors import Invalid, NotFound
from accc.services.projects import get_project
from accc.services.runtime import Runtime
from accc.services.sources import list_sources

#: YouTube counts vertical videos of up to three minutes as Shorts (checked: ADR-026).
LONGEST_SHORT_SECONDS = 180
#: Used when the channel profile sets no ``max_seconds``.
DEFAULT_TARGET_SECONDS = 60
SHORTEST_SECONDS = 8
#: How many other projects' scripts a new script is compared with (newest first).
COMPARE_WITH = 500


def list_scripts(session: Session, project_id: str) -> list[Script]:
    return list(
        session.scalars(
            select(Script).where(Script.project_id == project_id).order_by(Script.version.desc())
        )
    )


def get_script(session: Session, script_id: str) -> Script:
    script = session.get(Script, script_id)
    if script is None:
        raise NotFound(f"script '{script_id}' not found")
    return script


def current_script(session: Session, project_id: str) -> Script | None:
    found = drafts.current_approved(session, Script, project_id)
    return found if isinstance(found, Script) else None


def profile_number(profile: dict[str, Any], key: str, default: float) -> float:
    """A positive number from a channel profile, or the default."""
    value = profile.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return default
    return float(value)


def _earlier_scripts(session: Session, project: Project) -> list[EarlierScript]:
    latest = (
        select(Script.project_id, func.max(Script.version).label("version"))
        .where(Script.project_id != project.id)
        .group_by(Script.project_id)
        .subquery()
    )
    rows = session.execute(
        select(Script, Project)
        .join(
            latest,
            (Script.project_id == latest.c.project_id) & (Script.version == latest.c.version),
        )
        .join(Project, Project.id == Script.project_id)
        .order_by(Script.created_at.desc())
        .limit(COMPARE_WITH)
    )
    return [
        EarlierScript(
            project_id=other.id,
            project_title=other.title,
            channel_id=other.channel_id,
            version=script.version,
            title=script.title,
            body=script.body,
        )
        for script, other in rows
    ]


def length_findings(seconds: float, target: float, *, short: bool = True) -> list[Finding]:
    if short and seconds > LONGEST_SHORT_SECONDS:
        return [
            Finding(
                "too_long",
                CheckSeverity.WARNING,
                f"about {seconds:.0f}s of narration: a Short lasts at most 3 minutes, and "
                "pauses add a little more",
            )
        ]
    if seconds > target:
        return [
            Finding(
                "over_target",
                CheckSeverity.NOTICE,
                f"about {seconds:.0f}s of narration, longer than this channel's {target:.0f}s "
                "target",
            )
        ]
    if seconds < SHORTEST_SECONDS:
        return [
            Finding(
                "very_short",
                CheckSeverity.NOTICE,
                f"about {seconds:.0f}s of narration: very short for a video",
            )
        ]
    return []


def create_script(
    session: Session, runtime: Runtime, actor: Actor, project_id: str, data: ScriptCreate
) -> Script:
    project = get_project(session, project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    sources = {source.id: source for source in list_sources(session, project.id)}
    unknown = sorted({sid for claim in data.claims for sid in claim.source_ids} - set(sources))
    if unknown:
        raise Invalid(
            f"these sources are not recorded for this project: {', '.join(unknown)}",
            code="unknown_sources",
        )

    words = spoken_words(data.body)
    profile = project.channel.profile or {}
    seconds = estimate_seconds(len(words), profile_number(profile, "speed", 1.0))
    findings = check_originality(
        data.title, data.body, project.channel_id, _earlier_scripts(session, project)
    )
    findings += length_findings(
        seconds,
        profile_number(profile, "max_seconds", DEFAULT_TARGET_SECONDS),
        short=project.format != ProjectFormat.EPISODE,  # episodes may run longer (Milestone 5)
    )
    unsourced = sum(1 for claim in data.claims if not claim.source_ids)
    if unsourced:
        findings.append(
            Finding(
                "unsourced_claims",
                CheckSeverity.NOTICE,
                f"{unsourced} stated fact(s) have no source yet",
            )
        )

    version = drafts.next_version(session, Script, project.id)
    replaced = drafts.supersede_pending(session, Script, project.id, f"script v{version}")
    script = Script(
        id=new_id("scr"),
        project_id=project.id,
        version=version,
        title=data.title,
        body=data.body,
        notes=data.notes,
        claims=[claim.model_dump() for claim in data.claims],
        word_count=len(words),
        estimated_seconds=seconds,
        checks=[finding.to_dict() for finding in findings],
        status=DraftStatus.PENDING_APPROVAL,
        created_by=actor.label,
    )
    session.add(script)
    claims = [
        {
            "text": claim.text,
            "sources": [
                {"id": sid, "title": sources[sid].title, "url": sources[sid].url}
                for sid in claim.source_ids
            ],
        }
        for claim in data.claims
    ]
    drafts.request_review(
        session,
        runtime,
        actor,
        script,
        action=ApprovalAction.APPROVE_SCRIPT,
        project=project,
        title=f"Script v{version}: {data.title}",
        summary=(
            f"Script v{version} for '{project.title}': {len(words)} words, "
            f"about {seconds:.0f}s of narration"
        ),
        details={
            "script_id": script.id,
            "version": version,
            "title": data.title,
            "body": data.body,
            "notes": data.notes,
            "word_count": len(words),
            "estimated_seconds": seconds,
            "claims": claims,
            "checks": script.checks,
        },
    )
    audit.record(
        session,
        actor,
        "script.created",
        "script",
        script.id,
        {"project_id": project.id, "version": version, "superseded": replaced},
    )
    return script


def decide_script(
    session: Session, runtime: Runtime, actor: Actor, approval: Approval, approved: bool
) -> None:
    drafts.decide(session.get(Script, approval.subject_id), "script", approved)
