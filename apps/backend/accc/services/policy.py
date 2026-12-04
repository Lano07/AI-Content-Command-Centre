"""Glue between database rows and the pure policy rules in ``accc.domain.policy``."""

from __future__ import annotations

from accc import timeutil
from accc.database.models import Channel, Job, ModelRecord, Provider
from accc.domain.policy import (
    ChannelFacts,
    EnableCheck,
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


def job_decision(runtime: Runtime, job: Job) -> PolicyDecision:
    return evaluate_job(
        provider_facts(job.provider),
        model_facts(job.workflow.model),
        channel_facts(job.project.channel),
        today=timeutil.utcnow().date(),
        max_age_days=runtime.settings.provider_verification_max_age_days,
    )


def enable_check(runtime: Runtime, provider: Provider) -> EnableCheck:
    return check_enable_provider(
        provider_facts(provider),
        timeutil.utcnow().date(),
        runtime.settings.provider_verification_max_age_days,
    )
