"""Spend and licence policy (pure rules, no database)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest

from accc.domain.policy import (
    ChannelFacts,
    ModelFacts,
    PolicyDecision,
    ProviderFacts,
    check_enable_provider,
    check_model_licence,
    check_provider,
    evaluate_job,
)

TODAY = date(2026, 12, 4)
MAX_AGE = 180
PLAIN = ChannelFacts(id="plain", monetised=False)
MONETISED = ChannelFacts(id="money", monetised=True)


def provider(**changes: Any) -> ProviderFacts:
    base = ProviderFacts(
        id="p",
        cost_class="free",
        integration_status="available",
        execution="local",
        enabled=True,
        source="https://example.org/pricing",
        verified_on=TODAY,
    )
    return replace(base, **changes)


def model(use: str, verified_on: date | None = TODAY) -> ModelFacts:
    return ModelFacts(id="m", commercial_use=use, verified_on=verified_on)


def codes(decision: PolicyDecision) -> list[str]:
    return [r.code for r in decision.reasons]


def check(facts: ProviderFacts) -> PolicyDecision:
    return check_provider(facts, TODAY, MAX_AGE)


# -- spend -----------------------------------------------------------------------------


def test_free_enabled_provider_is_allowed() -> None:
    assert check(provider()).allowed


@pytest.mark.parametrize(
    ("cost", "code"),
    [
        ("paid", "provider_paid"),
        ("unknown", "provider_cost_unknown"),
        ("cheap", "provider_cost_unknown"),
    ],
)
def test_paid_and_unknown_cost_are_always_refused(cost: str, code: str) -> None:
    assert code in codes(check(provider(cost_class=cost)))
    enable = check_enable_provider(provider(cost_class=cost, enabled=False), TODAY, MAX_AGE)
    assert not enable.decision.allowed
    assert not enable.needs_approval


def test_trial_provider_can_only_be_enabled_through_an_approval() -> None:
    enable = check_enable_provider(provider(cost_class="trial", enabled=False), TODAY, MAX_AGE)
    assert enable.decision.allowed
    assert enable.needs_approval
    assert codes(check(provider(cost_class="trial", enabled=False))) == [
        "provider_trial_not_approved"
    ]
    assert check(provider(cost_class="trial", enabled=True)).allowed


def test_free_provider_enables_without_approval() -> None:
    enable = check_enable_provider(provider(enabled=False), TODAY, MAX_AGE)
    assert enable.decision.allowed
    assert not enable.needs_approval


def test_disabled_provider_is_refused() -> None:
    assert codes(check(provider(enabled=False))) == ["provider_disabled"]


@pytest.mark.parametrize(
    ("status", "code"),
    [("planned", "provider_not_integrated"), ("excluded", "provider_excluded")],
)
def test_provider_must_be_integrated(status: str, code: str) -> None:
    assert codes(check(provider(integration_status=status))) == [code]


def test_provider_needs_a_source() -> None:
    assert codes(check(provider(source="   "))) == ["provider_source_missing"]


def test_remote_provider_needs_a_verification_date() -> None:
    assert codes(check(provider(execution="remote", verified_on=None))) == ["provider_unverified"]


def test_remote_verification_expires_after_the_maximum_age() -> None:
    fresh = provider(execution="remote", verified_on=TODAY - timedelta(days=MAX_AGE))
    stale = provider(execution="remote", verified_on=TODAY - timedelta(days=MAX_AGE + 1))
    assert check(fresh).allowed
    assert codes(check(stale)) == ["provider_verification_stale"]


def test_local_providers_have_no_free_tier_to_expire() -> None:
    assert check(provider(verified_on=TODAY - timedelta(days=1000))).allowed
    assert check(provider(verified_on=None)).allowed


def test_every_problem_is_reported() -> None:
    facts = provider(cost_class="paid", integration_status="excluded", enabled=False, source="")
    assert codes(check(facts)) == [
        "provider_paid",
        "provider_excluded",
        "provider_source_missing",
        "provider_disabled",
    ]


# -- licences ----------------------------------------------------------------------------


def test_no_model_means_no_licence_check() -> None:
    assert check_model_licence(None, MONETISED).allowed


@pytest.mark.parametrize("channel", [PLAIN, MONETISED])
@pytest.mark.parametrize("use", ["unknown", "maybe"])
def test_unknown_licence_is_refused_everywhere(channel: ChannelFacts, use: str) -> None:
    assert codes(check_model_licence(model(use), channel)) == ["model_licence_unknown"]


@pytest.mark.parametrize("use", ["non_commercial", "conditional"])
def test_restricted_licences(use: str) -> None:
    refused = check_model_licence(model(use), MONETISED)
    assert codes(refused) == [f"model_{use}_on_monetised"]
    warned = check_model_licence(model(use), PLAIN)
    assert warned.allowed
    assert [w.code for w in warned.warnings] == [f"model_{use}"]


def test_monetised_channels_need_a_verified_licence() -> None:
    assert check_model_licence(model("allowed"), MONETISED).allowed
    assert codes(check_model_licence(model("allowed", None), MONETISED)) == [
        "model_licence_unverified"
    ]
    assert check_model_licence(model("allowed", None), PLAIN).allowed


def test_evaluate_job_combines_spend_and_licence() -> None:
    decision = evaluate_job(
        provider(enabled=False),
        model("non_commercial"),
        MONETISED,
        today=TODAY,
        max_age_days=MAX_AGE,
    )
    assert codes(decision) == ["provider_disabled", "model_non_commercial_on_monetised"]
    allowed = evaluate_job(
        provider(), model("conditional"), PLAIN, today=TODAY, max_age_days=MAX_AGE
    )
    assert allowed.allowed
    assert [w.code for w in allowed.warnings] == ["model_conditional"]


def test_helper_models_follow_the_same_licence_rules() -> None:
    """A model that only enlarges the frames still leaves its mark on the video."""

    def decide(*helpers: ModelFacts, channel: ChannelFacts = MONETISED) -> PolicyDecision:
        return evaluate_job(
            provider(),
            model("allowed"),
            channel,
            today=TODAY,
            max_age_days=MAX_AGE,
            helper_models=helpers,
        )

    assert decide(model("allowed"), model("allowed")).allowed
    assert codes(decide(model("allowed"), model("non_commercial"))) == [
        "model_non_commercial_on_monetised"
    ]
    assert codes(decide(model("allowed", None))) == ["model_licence_unverified"]
    assert codes(decide(model("unknown"), channel=PLAIN)) == ["model_licence_unknown"]
    plain = decide(model("conditional"), channel=PLAIN)
    assert plain.allowed and [w.code for w in plain.warnings] == ["model_conditional"]


def test_library_licences() -> None:
    from datetime import date

    from accc.domain.policy import ChannelFacts, LibraryFacts, check_library_licence

    paid, free = ChannelFacts("chn_paid", monetised=True), ChannelFacts("chn_free", monetised=False)
    checked = date(2026, 12, 1)

    def codes(use: str, channel: ChannelFacts, verified: date | None = checked) -> list[str]:
        decision = check_library_licence(LibraryFacts("lib_1", "Song", use, verified), channel)
        return [r.code for r in decision.reasons] + [w.code for w in decision.warnings]

    assert codes("allowed", paid) == []
    assert codes("allowed", paid, None) == ["library_licence_unverified"]
    assert codes("allowed", free, None) == []
    assert codes("non_commercial", paid) == ["library_licence_refused"]
    assert codes("conditional", paid) == ["library_licence_refused"]
    assert codes("non_commercial", free) == ["library_licence_limited"]
    assert codes("unknown", free) == ["library_licence_unknown"]
    assert codes("something-else", free) == ["library_licence_unknown"]
