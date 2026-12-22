"""Spend and licence policy: decides whether a job may run on a provider with a model.

The rules are deliberately simple and deny by default:

Spend (zero additional spending)
- ``paid`` and ``unknown`` providers are always refused.
- ``trial`` providers are refused unless the operator enabled them through an
  ``enable_trial_provider`` approval (enabling them is a locked approval action).
- A provider must be integrated (``available``) and enabled by the operator.
- Every provider needs a source for its facts. Remote providers (cloud services)
  also need a verification date no older than the configured maximum, because free
  tiers change; local and mock providers run on your own machine and have no tier.

Licences
- ``unknown`` licence: refused everywhere.
- ``non_commercial`` and ``conditional``: refused on monetised channels, allowed
  with a warning elsewhere.
- ``allowed``: fine, but monetised channels also need a recorded verification date.
- A workflow's helper models (say, one that enlarges a clip's frames) follow the same rules.
- Input files (from earlier jobs) carry the licence of the model that made them, so
  the same rules apply to them: a non-commercial image cannot reach a monetised
  channel by being rendered into a video.
- Creative library files (music) carry the licence recorded when they were added, and
  the same rules apply: unknown is refused everywhere, non-commercial and conditional
  are refused on monetised channels, and monetised channels need a check date.

Pure functions only: callers pass plain facts, so every rule is unit-tested.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from accc.domain.enums import CommercialUse, CostClass, Execution, IntegrationStatus


@dataclass(frozen=True)
class PolicyReason:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class PolicyDecision:
    reasons: tuple[PolicyReason, ...] = ()
    warnings: tuple[PolicyReason, ...] = ()

    @property
    def allowed(self) -> bool:
        return not self.reasons

    def merge(self, other: PolicyDecision) -> PolicyDecision:
        return PolicyDecision(self.reasons + other.reasons, self.warnings + other.warnings)


@dataclass(frozen=True)
class ProviderFacts:
    id: str
    cost_class: str
    integration_status: str
    execution: str
    enabled: bool
    source: str
    verified_on: date | None


@dataclass(frozen=True)
class ModelFacts:
    id: str
    commercial_use: str
    verified_on: date | None


@dataclass(frozen=True)
class LibraryFacts:
    """The licence of a creative library file (music), as recorded by the operator."""

    id: str
    title: str
    commercial_use: str
    verified_on: date | None


@dataclass(frozen=True)
class ChannelFacts:
    id: str
    monetised: bool


@dataclass(frozen=True)
class EnableCheck:
    """Result of checking whether the operator may switch a provider on."""

    decision: PolicyDecision
    needs_approval: bool = False  # trial providers: allowed only through an approval
    notes: tuple[str, ...] = field(default_factory=tuple)


def _provider_facts_reasons(
    provider: ProviderFacts, today: date, max_age_days: int
) -> list[PolicyReason]:
    """Rules about the provider itself (not about the operator's on/off switch)."""
    reasons: list[PolicyReason] = []
    cost = provider.cost_class
    if cost == CostClass.PAID:
        reasons.append(
            PolicyReason(
                "provider_paid",
                f"provider '{provider.id}' is paid; the zero-additional-spend rule refuses it",
            )
        )
    elif cost not in {CostClass.FREE, CostClass.TRIAL}:
        reasons.append(
            PolicyReason(
                "provider_cost_unknown",
                f"provider '{provider.id}' has an unknown cost; verify its pricing before use",
            )
        )
    status = provider.integration_status
    if status == IntegrationStatus.PLANNED:
        reasons.append(
            PolicyReason(
                "provider_not_integrated",
                f"provider '{provider.id}' is planned but not integrated yet",
            )
        )
    elif status != IntegrationStatus.AVAILABLE:
        reasons.append(
            PolicyReason("provider_excluded", f"provider '{provider.id}' is excluded from use")
        )
    if not provider.source.strip():
        reasons.append(
            PolicyReason(
                "provider_source_missing",
                f"provider '{provider.id}' has no source recorded for its cost and terms",
            )
        )
    if provider.execution == Execution.REMOTE:
        if provider.verified_on is None:
            reasons.append(
                PolicyReason(
                    "provider_unverified",
                    f"provider '{provider.id}' has never been verified (tier, quota and terms)",
                )
            )
        elif (today - provider.verified_on).days > max_age_days:
            reasons.append(
                PolicyReason(
                    "provider_verification_stale",
                    f"provider '{provider.id}' was last verified on {provider.verified_on}; "
                    f"re-check its free tier and terms (maximum age {max_age_days} days)",
                )
            )
    return reasons


def check_provider(provider: ProviderFacts, today: date, max_age_days: int) -> PolicyDecision:
    """May a job run on this provider right now?"""
    reasons = _provider_facts_reasons(provider, today, max_age_days)
    if not provider.enabled:
        code = (
            "provider_trial_not_approved"
            if provider.cost_class == CostClass.TRIAL
            else ("provider_disabled")
        )
        if code == "provider_trial_not_approved":
            message = (
                f"trial provider '{provider.id}' needs an approved enable_trial_provider request"
            )
        else:
            message = f"provider '{provider.id}' is switched off"
            if not reasons:  # nothing else stands in the way
                message += " (the operator can switch it on on the Providers page)"
        reasons.append(PolicyReason(code, message))
    return PolicyDecision(tuple(reasons))


def check_enable_provider(provider: ProviderFacts, today: date, max_age_days: int) -> EnableCheck:
    """May the operator switch this provider on? Trial providers need an approval step."""
    reasons = _provider_facts_reasons(provider, today, max_age_days)
    decision = PolicyDecision(tuple(reasons))
    needs_approval = decision.allowed and provider.cost_class == CostClass.TRIAL
    return EnableCheck(decision=decision, needs_approval=needs_approval)


def check_model_licence(model: ModelFacts | None, channel: ChannelFacts) -> PolicyDecision:
    """May output from this model be used on this channel?"""
    if model is None:
        return PolicyDecision()
    use = model.commercial_use
    reasons: list[PolicyReason] = []
    warnings: list[PolicyReason] = []
    if use == CommercialUse.UNKNOWN or use not in set(CommercialUse):
        reasons.append(
            PolicyReason(
                "model_licence_unknown",
                f"model '{model.id}' has no reviewed licence; check code and weight licences first",
            )
        )
    elif use in {CommercialUse.NON_COMMERCIAL, CommercialUse.CONDITIONAL}:
        label = "non-commercial" if use == CommercialUse.NON_COMMERCIAL else "conditional"
        if channel.monetised:
            reasons.append(
                PolicyReason(
                    f"model_{use}_on_monetised",
                    f"model '{model.id}' has a {label} licence and channel '{channel.id}' is "
                    "monetised",
                )
            )
        else:
            warnings.append(
                PolicyReason(
                    f"model_{use}",
                    f"model '{model.id}' has a {label} licence: do not reuse this output on a "
                    "monetised channel",
                )
            )
    elif channel.monetised and model.verified_on is None:
        reasons.append(
            PolicyReason(
                "model_licence_unverified",
                f"model '{model.id}' licence has no verification date; monetised channels "
                "require one",
            )
        )
    return PolicyDecision(tuple(reasons), tuple(warnings))


def check_input_licences(models: Sequence[ModelFacts], channel: ChannelFacts) -> PolicyDecision:
    """The licence rules again, for the models that made a job's input files."""
    reasons: list[PolicyReason] = []
    warnings: list[PolicyReason] = []
    for model in models:
        decision = check_model_licence(model, channel)
        reasons += [_as_input(r) for r in decision.reasons]
        warnings += [_as_input(w) for w in decision.warnings]
    return PolicyDecision(tuple(reasons), tuple(warnings))


def _as_input(reason: PolicyReason) -> PolicyReason:
    return PolicyReason(f"input_{reason.code}", f"an input file was made with {reason.message}")


def check_library_licence(item: LibraryFacts, channel: ChannelFacts) -> PolicyDecision:
    """May this library file (music) be used in a video for this channel?"""
    name = f"library item '{item.title}' ({item.id})"
    if item.commercial_use == CommercialUse.ALLOWED:
        if channel.monetised and item.verified_on is None:
            return PolicyDecision(
                reasons=(
                    PolicyReason(
                        "library_licence_unverified",
                        f"{name} has no licence check date; monetised channels need one",
                    ),
                )
            )
        return PolicyDecision()
    if item.commercial_use in (CommercialUse.NON_COMMERCIAL, CommercialUse.CONDITIONAL):
        label = (
            "non-commercial"
            if item.commercial_use == CommercialUse.NON_COMMERCIAL
            else ("conditional")
        )
        if channel.monetised:
            return PolicyDecision(
                reasons=(
                    PolicyReason(
                        "library_licence_refused",
                        f"{name} has a {label} licence and channel '{channel.id}' is monetised",
                    ),
                )
            )
        return PolicyDecision(
            warnings=(
                PolicyReason(
                    "library_licence_limited",
                    f"{name} has a {label} licence: never use it on a monetised channel",
                ),
            )
        )
    return PolicyDecision(
        reasons=(
            PolicyReason(
                "library_licence_unknown",
                f"{name} has no reviewed licence; record whether commercial use is allowed",
            ),
        )
    )


def evaluate_job(
    provider: ProviderFacts,
    model: ModelFacts | None,
    channel: ChannelFacts,
    *,
    today: date,
    max_age_days: int,
    helper_models: Sequence[ModelFacts] = (),
    input_models: Sequence[ModelFacts] = (),
    input_library: Sequence[LibraryFacts] = (),
) -> PolicyDecision:
    """The full check run when a job is created, approved and claimed."""
    decision = (
        check_provider(provider, today, max_age_days)
        .merge(check_model_licence(model, channel))
        .merge(check_input_licences(input_models, channel))
    )
    for helper in helper_models:
        decision = decision.merge(check_model_licence(helper, channel))
    for item in input_library:
        decision = decision.merge(check_library_licence(item, channel))
    return decision
