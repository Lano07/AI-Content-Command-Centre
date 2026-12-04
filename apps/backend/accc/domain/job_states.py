"""The job state machine.

Blueprint states, plus the paths needed for recovery:

    draft -> awaiting_approval -> queued -> claimed -> running -> uploading_result -> completed
    other: failed, cancelled, blocked_by_policy, waiting_for_provider

Recovery paths added to the blueprint:
    claimed/running/uploading_result -> queued   (lease expired: the worker disappeared)
    failed -> queued                             (retry, automatic or requested)

Every transition is checked here and recorded as a JobEvent by the service layer.
"""

from __future__ import annotations

from accc.domain.enums import JobStatus as S

TRANSITIONS: dict[S, frozenset[S]] = {
    S.DRAFT: frozenset(
        {S.AWAITING_APPROVAL, S.QUEUED, S.WAITING_FOR_PROVIDER, S.BLOCKED_BY_POLICY, S.CANCELLED}
    ),
    S.AWAITING_APPROVAL: frozenset(
        {S.QUEUED, S.WAITING_FOR_PROVIDER, S.BLOCKED_BY_POLICY, S.CANCELLED}
    ),
    S.QUEUED: frozenset({S.CLAIMED, S.WAITING_FOR_PROVIDER, S.BLOCKED_BY_POLICY, S.CANCELLED}),
    S.WAITING_FOR_PROVIDER: frozenset({S.QUEUED, S.BLOCKED_BY_POLICY, S.CANCELLED}),
    S.CLAIMED: frozenset({S.RUNNING, S.QUEUED, S.FAILED, S.CANCELLED}),
    S.RUNNING: frozenset({S.UPLOADING_RESULT, S.QUEUED, S.FAILED, S.CANCELLED}),
    S.UPLOADING_RESULT: frozenset({S.COMPLETED, S.QUEUED, S.FAILED, S.CANCELLED}),
    S.FAILED: frozenset({S.QUEUED, S.WAITING_FOR_PROVIDER, S.CANCELLED}),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
    S.BLOCKED_BY_POLICY: frozenset(),
}

#: A worker holds a lease on the job in these states.
LEASED: frozenset[S] = frozenset({S.CLAIMED, S.RUNNING, S.UPLOADING_RESULT})

#: The job still needs attention or work.
ACTIVE: frozenset[S] = frozenset(
    {S.DRAFT, S.AWAITING_APPROVAL, S.QUEUED, S.WAITING_FOR_PROVIDER} | LEASED
)

#: Nothing can happen to the job any more.
TERMINAL: frozenset[S] = frozenset(s for s, targets in TRANSITIONS.items() if not targets)


class InvalidTransition(Exception):
    def __init__(self, current: S, target: S) -> None:
        super().__init__(f"job cannot move from '{current}' to '{target}'")
        self.current = current
        self.target = target


def can_transition(current: S, target: S) -> bool:
    return target in TRANSITIONS[current]


def assert_transition(current: S | str, target: S | str) -> None:
    current_s, target_s = S(current), S(target)
    if not can_transition(current_s, target_s):
        raise InvalidTransition(current_s, target_s)
