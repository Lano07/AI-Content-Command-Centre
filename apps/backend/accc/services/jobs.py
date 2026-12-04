"""Jobs: creating them, moving them through the state machine, cancelling and retrying."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Approval, Job, JobEvent, Provider, Workflow
from accc.domain.actors import SYSTEM, Actor
from accc.domain.enums import ApprovalAction, ApprovalStatus, JobStatus, WorkflowStatus
from accc.domain.job_states import LEASED, TERMINAL, assert_transition
from accc.domain.policy import PolicyDecision
from accc.ids import new_id
from accc.registry.workflows import ParameterError, prepare_parameters
from accc.schemas.core import JobCreate
from accc.services import audit, storage
from accc.services.approvals import create_approval
from accc.services.errors import Conflict, Invalid, NotFound, PolicyDenied
from accc.services.policy import job_decision
from accc.services.projects import get_project
from accc.services.runtime import Runtime


def transition(
    session: Session,
    job: Job,
    to: JobStatus,
    actor: Actor | str,
    message: str = "",
    data: dict[str, Any] | None = None,
) -> JobEvent:
    """Move a job to a new state and record the event. Invalid moves raise."""
    assert_transition(job.status, to)
    event = JobEvent(
        job_id=job.id,
        from_status=job.status,
        to_status=to,
        actor=actor.label if isinstance(actor, Actor) else actor,
        message=message,
        data=data or {},
    )
    job.status = to
    session.add(event)
    return event


def resolve_workflow(session: Session, reference: str) -> Workflow:
    """Accept ``key@version`` or a bare key (newest active version)."""
    if "@" in reference:
        workflow = session.get(Workflow, reference)
    else:
        workflow = session.scalar(
            select(Workflow)
            .where(Workflow.key == reference, Workflow.status == WorkflowStatus.ACTIVE)
            .order_by(Workflow.version.desc())
            .limit(1)
        )
    if workflow is None:
        raise NotFound(f"workflow '{reference}' not found")
    return workflow


def get_job(session: Session, job_id: str) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFound(f"job '{job_id}' not found")
    return job


def list_jobs(
    session: Session,
    *,
    status: list[str] | None = None,
    project_id: str | None = None,
    limit: int = 100,
) -> list[Job]:
    query = select(Job).order_by(Job.created_at.desc(), Job.id.desc()).limit(limit)
    if status:
        query = query.where(Job.status.in_(status))
    if project_id:
        query = query.where(Job.project_id == project_id)
    return list(session.scalars(query))


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    counts = {status.value: 0 for status in JobStatus}
    counts.update(dict(rows))
    return counts


def _reasons(decision: PolicyDecision) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    return (
        [r.to_dict() for r in decision.reasons],
        [w.to_dict() for w in decision.warnings],
    )


def block_by_policy(
    session: Session, job: Job, decision: PolicyDecision, actor: Actor | str, when: str
) -> None:
    reasons, warnings = _reasons(decision)
    job.policy_reasons = reasons
    job.policy_warnings = warnings
    job.finished_at = timeutil.utcnow()
    transition(
        session,
        job,
        JobStatus.BLOCKED_BY_POLICY,
        actor,
        f"refused by policy {when}",
        {"reasons": reasons},
    )
    audit.record(
        session, actor, "job.blocked_by_policy", "job", job.id, {"when": when, "reasons": reasons}
    )


def create_job(session: Session, runtime: Runtime, actor: Actor, data: JobCreate) -> Job:
    project = get_project(session, data.project_id)
    if project.archived_at is not None:
        raise Invalid(f"project '{project.title}' is archived")
    if project.channel.archived_at is not None:
        raise Invalid(f"channel '{project.channel.name}' is archived")
    workflow = resolve_workflow(session, data.workflow_id)
    if workflow.status != WorkflowStatus.ACTIVE:
        raise Invalid(f"workflow '{workflow.id}' is {workflow.status}")
    provider_id = data.provider_id or workflow.providers[0]
    if provider_id not in workflow.providers:
        raise Invalid(
            f"workflow '{workflow.id}' cannot run on provider '{provider_id}' "
            f"(allowed: {', '.join(workflow.providers)})"
        )
    provider = session.get(Provider, provider_id)
    if provider is None:
        raise NotFound(f"provider '{provider_id}' not found")
    try:
        parameters = prepare_parameters(workflow.parameters_schema, data.parameters)
    except ParameterError as error:
        raise Invalid(
            "job parameters are invalid", code="invalid_parameters", problems=error.problems
        ) from None

    job = Job(
        id=new_id("job"),
        project=project,
        workflow=workflow,
        provider=provider,
        capability=workflow.capability,
        title=data.title or workflow.name,
        status=JobStatus.DRAFT,
        priority=data.priority,
        parameters=parameters,
        max_attempts=runtime.settings.max_job_attempts,
        requested_by=actor.label,
    )
    session.add(job)
    session.add(
        JobEvent(
            job_id=job.id,
            from_status=None,
            to_status=JobStatus.DRAFT,
            actor=actor.label,
            message=f"created by {actor.label}",
        )
    )
    session.flush()

    decision = job_decision(runtime, job)
    if not decision.allowed:
        block_by_policy(session, job, decision, SYSTEM, "at creation")
        return job

    _, warnings = _reasons(decision)
    job.policy_warnings = warnings
    if runtime.approval_policy.requires(ApprovalAction.RUN_GENERATION):
        approval = create_approval(
            session,
            action=ApprovalAction.RUN_GENERATION,
            subject_type="job",
            subject_id=job.id,
            project_id=project.id,
            title=f"Run '{job.title}'",
            summary=(
                f"{workflow.name} (v{workflow.version}) on {provider.name} "
                f"[{provider.cost_class}] for project '{project.title}'"
            ),
            details={
                "job_id": job.id,
                "workflow_id": workflow.id,
                "provider_id": provider.id,
                "provider_cost_class": provider.cost_class,
                "model_id": workflow.model_id,
                "parameters": parameters,
                "warnings": warnings,
            },
            requested_by=actor.label,
        )
        job.approval_id = approval.id
        transition(
            session,
            job,
            JobStatus.AWAITING_APPROVAL,
            SYSTEM,
            "waiting for the operator to approve generation",
            {"approval_id": approval.id},
        )
    else:
        transition(
            session,
            job,
            JobStatus.QUEUED,
            SYSTEM,
            "queued (generation approval is switched off in approval-policy.toml)",
        )
    audit.record(
        session,
        actor,
        "job.created",
        "job",
        job.id,
        {"workflow_id": workflow.id, "provider_id": provider.id, "status": job.status},
    )
    return job


def cancel_job(session: Session, runtime: Runtime, actor: Actor, job_id: str, reason: str) -> Job:
    job = get_job(session, job_id)
    if job.status in TERMINAL:
        raise Conflict(f"job is already {job.status}")
    leased = job.status in LEASED
    job.cancel_reason = reason or f"cancelled by {actor.label}"
    if leased:
        # Keep the lease hash: the worker's next heartbeat is answered with cancel_requested.
        job.cancel_requested = True
    job.finished_at = timeutil.utcnow()
    transition(session, job, JobStatus.CANCELLED, actor, job.cancel_reason, {"was_running": leased})
    if job.approval_id:
        approval = session.get(Approval, job.approval_id)
        if approval is not None and approval.status == ApprovalStatus.PENDING:
            approval.status = ApprovalStatus.CANCELLED
            approval.decision_note = "job was cancelled"
    storage.remove_staging(runtime.settings, job.id)
    audit.record(session, actor, "job.cancelled", "job", job.id, {"reason": job.cancel_reason})
    return job


def retry_job(session: Session, runtime: Runtime, actor: Actor, job_id: str) -> Job:
    job = get_job(session, job_id)
    if job.status != JobStatus.FAILED:
        raise Conflict(f"only failed jobs can be retried (this job is {job.status})")
    decision = job_decision(runtime, job)
    if not decision.allowed:
        reasons, _ = _reasons(decision)
        raise PolicyDenied("the policy refuses this job now", reasons=reasons)
    extra_attempt = job.attempt >= job.max_attempts
    if extra_attempt:
        job.max_attempts = job.attempt + 1
    job.error_code = None
    job.error_message = None
    job.finished_at = None
    transition(
        session,
        job,
        JobStatus.QUEUED,
        actor,
        f"retry requested by {actor.label}",
        {"extra_attempt_granted": extra_attempt},
    )
    audit.record(
        session,
        actor,
        "job.retry_requested",
        "job",
        job.id,
        {"attempt": job.attempt, "max_attempts": job.max_attempts},
    )
    return job
