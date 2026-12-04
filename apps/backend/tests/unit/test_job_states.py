"""The job state machine: allowed moves, recovery paths and terminal states."""

from __future__ import annotations

from itertools import pairwise

import pytest

from accc.domain.enums import JobStatus as S
from accc.domain.job_states import (
    ACTIVE,
    LEASED,
    TERMINAL,
    TRANSITIONS,
    InvalidTransition,
    assert_transition,
    can_transition,
)

HAPPY_PATH = [
    S.DRAFT,
    S.AWAITING_APPROVAL,
    S.QUEUED,
    S.CLAIMED,
    S.RUNNING,
    S.UPLOADING_RESULT,
    S.COMPLETED,
]


def test_every_status_has_rules() -> None:
    assert set(TRANSITIONS) == set(S)


def test_happy_path_is_allowed() -> None:
    for current, target in pairwise(HAPPY_PATH):
        assert can_transition(current, target), (current, target)


def test_terminal_states_have_no_exit() -> None:
    assert {S.COMPLETED, S.CANCELLED, S.BLOCKED_BY_POLICY} == TERMINAL
    for state in TERMINAL:
        assert not TRANSITIONS[state]


@pytest.mark.parametrize("state", sorted(LEASED))
def test_leased_states_can_recover(state: S) -> None:
    # lease expired -> queued; worker reported failure -> failed; operator -> cancelled
    for target in (S.QUEUED, S.FAILED, S.CANCELLED):
        assert can_transition(state, target)


def test_failed_jobs_can_be_retried_or_cancelled() -> None:
    assert can_transition(S.FAILED, S.QUEUED)
    assert can_transition(S.FAILED, S.CANCELLED)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.DRAFT, S.CLAIMED),
        (S.AWAITING_APPROVAL, S.CLAIMED),  # no running without approval
        (S.QUEUED, S.RUNNING),
        (S.QUEUED, S.COMPLETED),
        (S.CLAIMED, S.COMPLETED),
        (S.WAITING_FOR_PROVIDER, S.CLAIMED),
        (S.COMPLETED, S.QUEUED),
        (S.CANCELLED, S.QUEUED),
        (S.BLOCKED_BY_POLICY, S.QUEUED),
    ],
)
def test_invalid_moves_are_refused(current: S, target: S) -> None:
    assert not can_transition(current, target)
    with pytest.raises(InvalidTransition, match=f"from '{current}' to '{target}'"):
        assert_transition(current, target)


def test_assert_transition_accepts_strings() -> None:
    assert_transition("queued", "claimed")
    with pytest.raises(ValueError):
        assert_transition("queued", "nonsense")


def test_groups_are_consistent() -> None:
    assert LEASED <= ACTIVE
    assert not ACTIVE & TERMINAL
    assert S.FAILED not in ACTIVE
    assert S.FAILED not in TERMINAL
