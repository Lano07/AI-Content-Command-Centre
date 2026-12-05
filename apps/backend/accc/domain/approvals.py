"""Which actions need a human decision, and who may decide.

Locked actions always need the operator's approval and cannot be switched off
in configuration. ``run_generation`` (approving a generation job before it
runs), ``approve_script``, ``approve_storyboard`` and ``approve_character`` are on by
default and can be switched off.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from accc.domain.enums import ApprovalAction, Role

LOCKED_ACTIONS: frozenset[ApprovalAction] = frozenset(
    {
        ApprovalAction.ACCEPT_RESULT,
        ApprovalAction.DELETE_PROJECT,
        ApprovalAction.DELETE_ASSET,
        ApprovalAction.UPLOAD_PRIVATE,
        ApprovalAction.PUBLISH_PUBLIC,
        ApprovalAction.SCHEDULE_PUBLISH,
        ApprovalAction.CONNECT_ACCOUNT,
        ApprovalAction.ENABLE_TRIAL_PROVIDER,
    }
)

CONFIGURABLE_DEFAULTS: Mapping[ApprovalAction, bool] = {
    ApprovalAction.RUN_GENERATION: True,
    # Scripts and storyboards are drafts: reviewing them is on by default, but it guards
    # quality, not spending (every generation job they lead to is approved on its own).
    ApprovalAction.APPROVE_SCRIPT: True,
    ApprovalAction.APPROVE_STORYBOARD: True,
    # A character version (look, palette, voice, poses) is a draft too (Milestone 5).
    ApprovalAction.APPROVE_CHARACTER: True,
}

#: Only the human operator decides approvals. Agents and workers never do.
DECIDER_ROLES: frozenset[Role] = frozenset({Role.OPERATOR})


class ApprovalPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class ApprovalPolicy:
    required: Mapping[ApprovalAction, bool]

    def requires(self, action: ApprovalAction | str) -> bool:
        action = ApprovalAction(action)
        if action in LOCKED_ACTIONS:
            return True
        return self.required.get(action, True)

    def as_dict(self) -> dict[str, dict[str, bool]]:
        return {
            action.value: {"required": self.requires(action), "locked": action in LOCKED_ACTIONS}
            for action in ApprovalAction
        }


def build_approval_policy(settings: Mapping[str, bool] | None = None) -> ApprovalPolicy:
    """Build the policy from ``{action: required}``; refuse to weaken a locked action."""
    required: dict[ApprovalAction, bool] = dict(CONFIGURABLE_DEFAULTS)
    for raw_action, value in (settings or {}).items():
        try:
            action = ApprovalAction(raw_action)
        except ValueError:
            raise ApprovalPolicyError(f"unknown approval action '{raw_action}'") from None
        if not isinstance(value, bool):
            raise ApprovalPolicyError(f"'{raw_action}.required' must be true or false")
        if action in LOCKED_ACTIONS and value is not True:
            raise ApprovalPolicyError(
                f"'{raw_action}' is a locked action and always requires approval"
            )
        required[action] = value
    return ApprovalPolicy(required=required)


def can_decide(role: Role | str) -> bool:
    return Role(role) in DECIDER_ROLES
