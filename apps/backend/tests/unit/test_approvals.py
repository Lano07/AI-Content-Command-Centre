"""Which actions need the operator, and the approval-policy.toml file."""

from __future__ import annotations

from pathlib import Path

import pytest

from accc.domain.approvals import (
    LOCKED_ACTIONS,
    ApprovalPolicyError,
    build_approval_policy,
    can_decide,
)
from accc.domain.enums import ApprovalAction, Role
from accc.registry import RegistryError
from accc.registry.approval_policy import load_approval_policy

REPO = Path(__file__).resolve().parents[4]


def test_by_default_every_action_needs_approval() -> None:
    policy = build_approval_policy()
    assert all(policy.requires(action) for action in ApprovalAction)


def test_only_run_generation_can_be_switched_off() -> None:
    policy = build_approval_policy({"run_generation": False})
    assert not policy.requires("run_generation")
    assert policy.requires(ApprovalAction.ACCEPT_RESULT)
    assert policy.as_dict()["run_generation"] == {"required": False, "locked": False}
    assert policy.as_dict()["publish_public"] == {"required": True, "locked": True}


@pytest.mark.parametrize("action", sorted(LOCKED_ACTIONS))
def test_locked_actions_cannot_be_weakened(action: ApprovalAction) -> None:
    with pytest.raises(ApprovalPolicyError, match="locked"):
        build_approval_policy({action.value: False})
    assert build_approval_policy({action.value: True}).requires(action)


def test_unknown_actions_and_bad_values_are_refused() -> None:
    with pytest.raises(ApprovalPolicyError, match="unknown approval action"):
        build_approval_policy({"launch_rockets": True})
    with pytest.raises(ApprovalPolicyError, match="true or false"):
        build_approval_policy({"run_generation": "no"})  # type: ignore[dict-item]


def test_only_the_operator_decides() -> None:
    assert can_decide(Role.OPERATOR)
    for role in (Role.AGENT, Role.WORKER, Role.SYSTEM):
        assert not can_decide(role)


def test_policy_file(tmp_path: Path) -> None:
    path = tmp_path / "approval-policy.toml"
    assert load_approval_policy(path).requires("run_generation")  # no file: defaults
    path.write_text('[run_generation]\nrequired = false\nnote = "testing"\n', encoding="utf-8")
    assert not load_approval_policy(path).requires("run_generation")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[publish_public]\nrequired = false\n", "locked"),
        ("[run_generation]\nrequired = false\nextra = 1\n", "may only contain"),
        ("run_generation = false\n", "may only contain"),
        ("[run_generation\n", "invalid TOML"),
    ],
)
def test_policy_file_errors(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "approval-policy.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(RegistryError, match=message):
        load_approval_policy(path)


def test_repository_policy_requires_generation_approval() -> None:
    policy = load_approval_policy(REPO / "config" / "approval-policy.toml")
    assert policy.requires("run_generation")
