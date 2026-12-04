"""Glue between database rows and the pure policy rules in ``accc.domain.policy``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.database.models import Asset, Channel, Job, LibraryItem, ModelRecord, Provider
from accc.domain.policy import (
    ChannelFacts,
    EnableCheck,
    LibraryFacts,
    ModelFacts,
    PolicyDecision,
    ProviderFacts,
    check_enable_provider,
    evaluate_job,
)
from accc.services.runtime import Runtime


def provider_facts(provider: Provider) -> ProviderFacts:
    return ProviderFacts(
        id=provider.id,
        cost_class=provider.cost_class,
        integration_status=provider.integration_status,
        execution=provider.execution,
        enabled=provider.enabled,
        source=provider.source,
        verified_on=provider.verified_on,
    )


def model_facts(model: ModelRecord | None) -> ModelFacts | None:
    if model is None:
        return None
    return ModelFacts(
        id=model.id, commercial_use=model.commercial_use, verified_on=model.verified_on
    )


def channel_facts(channel: Channel) -> ChannelFacts:
    return ChannelFacts(id=channel.id, monetised=channel.monetised)


def input_model_facts(session: Session, job: Job) -> list[ModelFacts]:
    """The models that made the job's input files (from each file's provenance)."""
    asset_ids = [item["asset_id"] for item in job.inputs or []]
    if not asset_ids:
        return []
    model_ids = set()
    for asset in session.scalars(select(Asset).where(Asset.id.in_(asset_ids))):
        model_id = (asset.meta or {}).get("provenance", {}).get("model_id")
        if model_id:
            model_ids.add(model_id)
    facts = []
    for model_id in sorted(model_ids):
        model = session.get(ModelRecord, model_id)
        if model is not None:
            facts.append(ModelFacts(model.id, model.commercial_use, model.verified_on))
        else:
            facts.append(ModelFacts(model_id, "unknown", None))
    return facts


def library_facts(item: LibraryItem) -> LibraryFacts:
    return LibraryFacts(item.id, item.title, item.commercial_use, item.verified_on)


def input_library_facts(session: Session, job: Job) -> list[LibraryFacts]:
    """The licences of the creative library files among the job's inputs (music)."""
    asset_ids = [item["asset_id"] for item in job.inputs or []]
    if not asset_ids:
        return []
    facts = []
    for asset in session.scalars(select(Asset).where(Asset.id.in_(asset_ids))):
        item_id = (asset.meta or {}).get("library_item_id")
        if not item_id:
            continue
        item = session.get(LibraryItem, item_id)
        if item is not None:
            facts.append(library_facts(item))
        else:
            facts.append(LibraryFacts(str(item_id), asset.filename, "unknown", None))
    return facts


def job_decision(runtime: Runtime, job: Job) -> PolicyDecision:
    session = Session.object_session(job)
    return evaluate_job(
        provider_facts(job.provider),
        model_facts(job.workflow.model),
        channel_facts(job.project.channel),
        today=timeutil.utcnow().date(),
        max_age_days=runtime.settings.provider_verification_max_age_days,
        input_models=input_model_facts(session, job) if session is not None else [],
        input_library=input_library_facts(session, job) if session is not None else [],
    )


def enable_check(runtime: Runtime, provider: Provider) -> EnableCheck:
    return check_enable_provider(
        provider_facts(provider),
        timeutil.utcnow().date(),
        runtime.settings.provider_verification_max_age_days,
    )
