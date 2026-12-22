"""Bring the database registries in line with the files in config/ and workflows/.

Rules that keep the operator in control:
- Synchronising never switches a provider on, with one exception: a brand-new
  ``mock`` provider (local placeholder media) that passes the policy.
- When a provider's policy facts change (cost class, verification, source, ...)
  it is switched off until the operator re-enables it.
- Workflow versions are immutable: a changed file with the same version is an error.
- Rows are never deleted (jobs refer to them); removed entries are flagged instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from accc.database.models import ModelRecord, Provider, Workflow
from accc.domain.actors import SYSTEM
from accc.domain.enums import ProviderKind, WorkflowStatus
from accc.registry import RegistryError
from accc.registry.providers import ModelSpec, ProviderConfig, ProviderSpec
from accc.registry.workflows import LoadedWorkflow
from accc.services import audit
from accc.services.policy import enable_check, helper_model_ids
from accc.services.providers_ops import requeue_waiting_jobs
from accc.services.runtime import Runtime


@dataclass
class SyncReport:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    disabled: list[str] = field(default_factory=list)
    flagged: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = []
        for label, items in (
            ("created", self.created),
            ("updated", self.updated),
            ("disabled for review", self.disabled),
            ("removed from files", self.flagged),
        ):
            if items:
                out.append(f"{label}: {', '.join(items)}")
        return out or ["registries already up to date"]


def _apply_provider_spec(provider: Provider, spec: ProviderSpec) -> None:
    provider.name = spec.name
    provider.kind = spec.kind
    provider.execution = spec.execution
    provider.transport = spec.transport
    provider.cost_class = spec.cost_class
    provider.integration_status = spec.integration_status
    provider.capabilities = list(spec.capabilities)
    provider.source = spec.source
    provider.terms_url = spec.terms_url
    provider.verified_on = spec.verified_on
    provider.quota_notes = spec.quota_notes
    provider.notes = spec.notes
    provider.facts_checksum = spec.facts_checksum()
    provider.in_config = True


def _apply_model_spec(model: ModelRecord, spec: ModelSpec) -> None:
    model.name = spec.name
    model.capability = spec.capability
    model.code_licence = spec.code_licence
    model.weights_licence = spec.weights_licence
    model.commercial_use = spec.commercial_use
    model.licence_url = spec.licence_url
    model.source_url = spec.source_url
    model.verified_on = spec.verified_on
    model.notes = spec.notes
    model.in_config = True


def _licence_facts(model: ModelRecord) -> dict[str, object]:
    return {
        "code_licence": model.code_licence,
        "weights_licence": model.weights_licence,
        "commercial_use": model.commercial_use,
        "verified_on": model.verified_on.isoformat() if model.verified_on else None,
    }


def check_workflow_references(config: ProviderConfig, workflows: list[LoadedWorkflow]) -> None:
    errors = []
    for loaded in workflows:
        spec = loaded.spec
        for model_id in [spec.model, *helper_model_ids(spec.engine_config)]:
            if model_id and config.model(model_id) is None:
                errors.append(f"{loaded.source_path}: model '{model_id}' is not in providers.toml")
        for provider_id in spec.providers:
            provider = config.provider(provider_id)
            if provider is None:
                errors.append(
                    f"{loaded.source_path}: provider '{provider_id}' is not in providers.toml"
                )
            elif spec.capability not in provider.capabilities:
                errors.append(
                    f"{loaded.source_path}: provider '{provider_id}' does not offer "
                    f"capability '{spec.capability}'"
                )
    if errors:
        raise RegistryError("workflow references are invalid:\n" + "\n".join(errors))


def sync_registries(
    session: Session, runtime: Runtime, config: ProviderConfig, workflows: list[LoadedWorkflow]
) -> SyncReport:
    check_workflow_references(config, workflows)
    report = SyncReport()
    _check_workflow_immutability(session, workflows)

    # Models first: workflows refer to them.
    models = {m.id: m for m in session.scalars(select(ModelRecord))}
    for spec in config.models:
        model = models.get(spec.id)
        if model is None:
            model = ModelRecord(id=spec.id)
            _apply_model_spec(model, spec)
            session.add(model)
            report.created.append(f"model {spec.id}")
            audit.record(
                session, SYSTEM, "model.registered", "model", spec.id, _licence_facts(model)
            )
            continue
        before = _licence_facts(model)
        was_in_config = model.in_config
        _apply_model_spec(model, spec)
        after = _licence_facts(model)
        if before != after or not was_in_config:
            report.updated.append(f"model {spec.id}")
            audit.record(
                session,
                SYSTEM,
                "model.licence_changed",
                "model",
                spec.id,
                {"from": before, "to": after},
            )
    configured_models = {m.id for m in config.models}
    for model in models.values():
        if model.id not in configured_models and model.in_config:
            model.in_config = False
            report.flagged.append(f"model {model.id}")
            audit.record(session, SYSTEM, "model.removed_from_config", "model", model.id)

    providers = {p.id: p for p in session.scalars(select(Provider))}
    for spec in config.providers:
        provider = providers.get(spec.id)
        if provider is None:
            provider = Provider(id=spec.id, enabled=False)
            _apply_provider_spec(provider, spec)
            session.add(provider)
            check = enable_check(runtime, provider)
            if (
                spec.kind == ProviderKind.MOCK
                and check.decision.allowed
                and not check.needs_approval
            ):
                provider.enabled = True
            report.created.append(f"provider {spec.id}")
            audit.record(
                session,
                SYSTEM,
                "provider.registered",
                "provider",
                spec.id,
                {**spec.facts(), "enabled": provider.enabled},
            )
            continue
        facts_changed = provider.facts_checksum != spec.facts_checksum()
        was_in_config = provider.in_config
        _apply_provider_spec(provider, spec)
        if facts_changed:
            report.updated.append(f"provider {spec.id}")
            disabled = provider.enabled
            provider.enabled = False
            if disabled:
                report.disabled.append(f"provider {spec.id}")
            audit.record(
                session,
                SYSTEM,
                "provider.facts_changed",
                "provider",
                spec.id,
                {"facts": spec.facts(), "disabled_for_review": disabled},
            )
        elif not was_in_config:
            report.updated.append(f"provider {spec.id}")
        if provider.enabled:
            requeue_waiting_jobs(session, runtime, provider, SYSTEM)
    configured_providers = {p.id for p in config.providers}
    for provider in providers.values():
        if provider.id not in configured_providers and provider.in_config:
            provider.in_config = False
            provider.enabled = False
            report.flagged.append(f"provider {provider.id}")
            audit.record(session, SYSTEM, "provider.removed_from_config", "provider", provider.id)

    session.flush()
    existing = {w.id: w for w in session.scalars(select(Workflow))}
    on_disk = set()
    for loaded in workflows:
        spec = loaded.spec
        on_disk.add(spec.id)
        workflow = existing.get(spec.id)
        if workflow is None:
            session.add(
                Workflow(
                    id=spec.id,
                    key=spec.key,
                    version=spec.version,
                    name=spec.name,
                    description=spec.description,
                    engine=spec.engine,
                    capability=spec.capability,
                    model_id=spec.model,
                    providers=list(spec.providers),
                    parameters_schema=spec.parameters,
                    inputs=[i.model_dump() for i in spec.inputs],
                    outputs=[o.model_dump() for o in spec.outputs],
                    limits=spec.limits.model_dump(),
                    engine_config=spec.engine_config,
                    checksum=spec.checksum(),
                    source_path=loaded.source_path,
                    status=spec.status,
                )
            )
            report.created.append(f"workflow {spec.id}")
            audit.record(
                session,
                SYSTEM,
                "workflow.registered",
                "workflow",
                spec.id,
                {"checksum": spec.checksum(), "source": loaded.source_path},
            )
            continue
        changed = workflow.status != spec.status or workflow.source_path != loaded.source_path
        if changed:
            audit.record(
                session,
                SYSTEM,
                "workflow.status_changed",
                "workflow",
                spec.id,
                {"from": workflow.status, "to": spec.status},
            )
            workflow.status = spec.status
            workflow.source_path = loaded.source_path
            report.updated.append(f"workflow {spec.id}")
    for workflow in existing.values():
        if workflow.id not in on_disk and workflow.status != WorkflowStatus.DEPRECATED:
            workflow.status = WorkflowStatus.DEPRECATED
            report.flagged.append(f"workflow {workflow.id}")
            audit.record(session, SYSTEM, "workflow.removed_from_disk", "workflow", workflow.id)
    return report


def _check_workflow_immutability(session: Session, workflows: list[LoadedWorkflow]) -> None:
    registered = {w.id: w for w in session.scalars(select(Workflow))}
    errors = []
    for loaded in workflows:
        workflow = registered.get(loaded.spec.id)
        if workflow is not None and workflow.checksum != loaded.spec.checksum():
            errors.append(
                f"{loaded.source_path}: {loaded.spec.id} changed after it was registered. "
                f"Workflow versions are immutable: save the change as version "
                f"{loaded.spec.version + 1} in a new file (or undo the edit)."
            )
    if errors:
        raise RegistryError("\n".join(errors))
