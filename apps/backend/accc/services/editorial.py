"""The editorial checklist of a finished video, and the quality reviewer's report (ADR-028).

The blueprint asks for a review checklist that keeps human judgement. Automatic items are
worked out afresh from the project's records each time; manual items are ticked by the
operator. A video can be approved only when every manual item is ticked, the decision on
YouTube's synthetic-content label is made, and no automatic item fails. The quality
reviewer (Claude Code) may add a report, but cannot tick anything.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Asset, EditorialReview, Job, Project, Script, Storyboard
from accc.domain.actors import Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import AssetStatus, Audience, DraftStatus
from accc.ids import new_id
from accc.schemas.pipeline import ChecklistItemOut, EditorialOut, EditorialUpdate, QualityReport
from accc.services import audit
from accc.services.assets import get_asset, is_finished_video
from accc.services.errors import Conflict, Forbidden, Invalid
from accc.services.productions import production_for_job

#: A track in this many other projects of the same channel gets a warning.
MUSIC_REUSE_LIMIT = 3

#: What the operator confirms by hand. The keys are stored; the labels may be reworded.
MANUAL_ITEMS: tuple[tuple[str, str], ...] = (
    ("facts_checked", "The facts in the script match their sources"),
    ("original_value", "It adds something new: not a near-copy of earlier videos"),
    (
        "rights_cleared",
        "No third-party material without rights: pictures, music, logos, characters, people",
    ),
    ("not_misleading", "The title, the opening and the pictures match what the video delivers"),
    ("audience_fit", "Suitable for the channel's audience"),
)


#: Also confirmed by hand when the channel's audience is made for kids (Milestone 5): from
#: YouTube's quality principles for kids and family content and its child safety policy
#: (checked 5 Dec 2026; docs/decisions.md, ADR-036).
KIDS_ITEMS: tuple[tuple[str, str], ...] = (
    ("kids_safe", "Nothing frightening, violent or unsafe that a child could copy"),
    ("kids_no_promotion", "No products, brands, or calls to buy, subscribe or comment"),
    ("kids_kind", "Kind characters: no bullying, meanness or disrespect played for laughs"),
    ("kids_clear", "Easy to follow: a clear beginning, middle and end, clear voices, simple words"),
    (
        "kids_honest",
        "Honest title and pictures: nothing sensational, bizarre or falsely educational",
    ),
)


def manual_items(session: Session, asset: Asset) -> tuple[tuple[str, str], ...]:
    """What the operator confirms for this video: kids channels have more to confirm."""
    project = session.get(Project, asset.project_id)
    kids = project is not None and project.channel.audience == Audience.MADE_FOR_KIDS
    return MANUAL_ITEMS + KIDS_ITEMS if kids else MANUAL_ITEMS


def _video(session: Session, asset_id: str) -> Asset:
    asset = get_asset(session, asset_id)
    if not is_finished_video(asset):
        raise Invalid("only a finished video has an editorial checklist", code="not_a_video")
    return asset


def _review(session: Session, asset: Asset) -> EditorialReview | None:
    return session.scalar(select(EditorialReview).where(EditorialReview.asset_id == asset.id))


def _auto(key: str, label: str, state: str, detail: str) -> ChecklistItemOut:
    return ChecklistItemOut(key=key, label=label, kind="auto", state=state, detail=detail)


def _automatic_items(session: Session, asset: Asset) -> list[ChecklistItemOut]:
    items: list[ChecklistItemOut] = []
    job = session.get(Job, asset.job_id) if asset.job_id else None

    report = None
    if job is not None:
        report = session.scalar(select(Asset).where(Asset.job_id == job.id, Asset.role == "report"))
    if report is None:
        items.append(_auto("export_checks", "Export checks", "warn", "no check report found"))
    else:
        passed = (report.meta or {}).get("passed")
        items.append(
            _auto(
                "export_checks",
                "Export checks",
                "pass" if passed else "fail",
                "resolution, codecs, frame rate, duration and loudness passed"
                if passed
                else "the export checks did not pass",
            )
        )

    production = production_for_job(session, job.id) if job is not None else None
    storyboard = session.get(Storyboard, production.storyboard_id) if production else None
    script = session.get(Script, storyboard.script_id) if storyboard else None
    if script is None or storyboard is None:
        na = "made without a script and storyboard"
        items += [
            _auto("approved_drafts", "Approved script and storyboard", "n/a", na),
            _auto("claims_sourced", "Stated facts have sources", "n/a", na),
            _auto("originality", "Originality checks", "n/a", na),
        ]
    else:
        drafts_ok = (
            script.status == DraftStatus.APPROVED and storyboard.status == DraftStatus.APPROVED
        )
        items.append(
            _auto(
                "approved_drafts",
                "Approved script and storyboard",
                "pass" if drafts_ok else "fail",
                f"script v{script.version} ({script.status}), "
                f"storyboard v{storyboard.version} ({storyboard.status})",
            )
        )
        claims = script.claims or []
        unsourced = [c["text"] for c in claims if not c.get("source_ids")]
        if not claims:
            items.append(
                _auto("claims_sourced", "Stated facts have sources", "pass", "no stated facts")
            )
        else:
            items.append(
                _auto(
                    "claims_sourced",
                    "Stated facts have sources",
                    "warn" if unsourced else "pass",
                    f"{len(unsourced)} of {len(claims)} facts have no source: "
                    + "; ".join(unsourced[:3])
                    if unsourced
                    else f"all {len(claims)} facts have sources",
                )
            )
        near = [c for c in script.checks or [] if c.get("code") == "near_copy"]
        notes = [c for c in script.checks or [] if c.get("code") != "near_copy"]
        items.append(
            _auto(
                "originality",
                "Originality checks",
                "warn" if near else "pass",
                near[0]["message"]
                if near
                else (f"{len(notes)} notice(s)" if notes else "no repetition found"),
            )
        )

    warnings = list(job.policy_warnings or []) if job is not None else []
    music = _music_inputs(session, job)
    items.append(_music_variety(session, asset, music))
    credits = [m.meta.get("attribution") for m in music if (m.meta or {}).get("attribution")]
    detail = (
        "; ".join(w.get("message", "") for w in warnings) or "the spend and licence policy passed"
    )
    if credits:
        detail += f"; credit in the description: {' | '.join(credits)}"
    items.append(
        _auto("licences", "Licences of models and music", "warn" if warnings else "pass", detail)
    )
    return items


def _music_variety(session: Session, asset: Asset, music: list[Asset]) -> ChecklistItemOut:
    """Is the same track behind many of the channel's videos? (YouTube's spam policy names
    reusing the same background music across many videos as mass production.)"""
    label = "Music variety"
    track_ids = {m.meta.get("library_item_id") for m in music if m.meta.get("library_item_id")}
    if not track_ids:
        return _auto("music_variety", label, "n/a", "no library music in this video")
    project = session.get(Project, asset.project_id)
    others = session.scalars(
        select(Asset.project_id)
        .join(Project, Project.id == Asset.project_id)
        .where(
            Asset.role == "music",
            Asset.project_id != asset.project_id,
            Project.channel_id == (project.channel_id if project else ""),
        )
    )
    uses = 0
    for other in set(others):
        metas = session.scalars(
            select(Asset.meta).where(Asset.project_id == other, Asset.role == "music")
        )
        if any((m or {}).get("library_item_id") in track_ids for m in metas):
            uses += 1
    if uses >= MUSIC_REUSE_LIMIT:
        return _auto(
            "music_variety",
            label,
            "warn",
            f"this track is also in {uses} other projects on this channel; YouTube's spam policy "
            "counts the same background music across many videos as mass production",
        )
    return _auto(
        "music_variety", label, "pass", f"this track is in {uses} other project(s) on this channel"
    )


def _music_inputs(session: Session, job: Job | None) -> list[Asset]:
    if job is None:
        return []
    ids = [item["asset_id"] for item in job.inputs or [] if item.get("role") == "music"]
    return list(session.scalars(select(Asset).where(Asset.id.in_(ids)))) if ids else []


def checklist(session: Session, asset_id: str) -> EditorialOut:
    asset = _video(session, asset_id)
    review = _review(session, asset)
    answers: dict[str, Any] = review.answers if review else {}
    items = _automatic_items(session, asset)
    for key, label in manual_items(session, asset):
        answer = answers.get(key) or {}
        ticked = bool(answer.get("checked"))
        items.append(
            ChecklistItemOut(
                key=key,
                label=label,
                kind="manual",
                state="checked" if ticked else "unchecked",
                detail="",
                checked_by=answer.get("by") if ticked else None,
                checked_at=answer.get("at") if ticked else None,
            )
        )
    synthetic = review.synthetic_media if review else None
    missing = [i.label for i in items if i.kind == "manual" and i.state != "checked"]
    missing += [f"{i.label} (failed)" for i in items if i.kind == "auto" and i.state == "fail"]
    if synthetic is None:
        missing.append(
            "Decide whether the video needs YouTube's altered or synthetic content label"
        )
    return EditorialOut(
        asset_id=asset.id,
        project_id=asset.project_id,
        items=items,
        synthetic_media=synthetic,
        notes=review.notes if review else "",
        report=review.report if review else {},
        complete=not missing,
        missing=missing,
    )


def _ensure_review(session: Session, asset: Asset) -> EditorialReview:
    review = _review(session, asset)
    if review is None:
        review = EditorialReview(id=new_id("edr"), project_id=asset.project_id, asset_id=asset.id)
        session.add(review)
    return review


def update(session: Session, actor: Actor, asset_id: str, data: EditorialUpdate) -> EditorialOut:
    """The operator ticks items and records the synthetic-content decision."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator fills in the editorial checklist", code="operator_only")
    asset = _video(session, asset_id)
    if asset.status != AssetStatus.PENDING_REVIEW:
        raise Conflict(f"the video is already {asset.status}; its checklist is closed")
    known = {key for key, _ in manual_items(session, asset)}
    unknown = sorted(set(data.answers) - known)
    if unknown:
        raise Invalid(f"unknown checklist items: {', '.join(unknown)}", code="unknown_items")
    review = _ensure_review(session, asset)
    answers = dict(review.answers or {})
    now = timeutil.utcnow().isoformat()
    for key, ticked in data.answers.items():
        answers[key] = {"checked": ticked, "by": actor.label, "at": now}
    review.answers = answers
    if data.synthetic_media is not None:
        review.synthetic_media = data.synthetic_media
    if data.notes is not None:
        review.notes = data.notes
    audit.record(
        session,
        actor,
        "editorial.updated",
        "asset",
        asset.id,
        {"answers": data.answers, "synthetic_media": data.synthetic_media},
    )
    session.flush()
    return checklist(session, asset.id)


def add_report(session: Session, actor: Actor, asset_id: str, data: QualityReport) -> EditorialOut:
    """The quality reviewer's report (the agent or the operator). The latest report counts."""
    asset = _video(session, asset_id)
    review = _ensure_review(session, asset)
    review.report = {
        **data.model_dump(),
        "by": actor.label,
        "at": timeutil.utcnow().isoformat(),
    }
    audit.record(
        session,
        actor,
        "editorial.report",
        "asset",
        asset.id,
        {"recommendation": data.recommendation, "findings": len(data.findings)},
    )
    session.flush()
    return checklist(session, asset.id)


def require_complete(session: Session, asset: Asset) -> None:
    """Refuse to approve a video whose checklist is not complete."""
    state = checklist(session, asset.id)
    if not state.complete:
        raise Conflict(
            "the editorial checklist is not complete: " + "; ".join(state.missing),
            code="checklist_incomplete",
            missing=state.missing,
        )


def music_credits(session: Session, asset: Asset) -> list[str]:
    """The credit lines the music's licences ask for, for the video's description."""
    job = session.get(Job, asset.job_id) if asset.job_id else None
    music = _music_inputs(session, job)
    return [str(m.meta["attribution"]) for m in music if (m.meta or {}).get("attribution")]
