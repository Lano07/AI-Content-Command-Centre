"""Approval policy file: ``config/approval-policy.toml``."""

from __future__ import annotations

import tomllib
from pathlib import Path

from accc.domain.approvals import ApprovalPolicy, ApprovalPolicyError, build_approval_policy
from accc.registry import RegistryError


def load_approval_policy(path: Path) -> ApprovalPolicy:
    """Read ``[action] required = true|false`` tables. A missing file means the defaults."""
    if not path.is_file():
        return build_approval_policy()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise RegistryError(f"{path.name}: invalid TOML: {error}") from None
    settings: dict[str, bool] = {}
    for action, table in data.items():
        if not isinstance(table, dict) or set(table) - {"required", "note"}:
            raise RegistryError(
                f"{path.name}: [{action}] may only contain 'required' (and an optional 'note')"
            )
        if "required" in table:
            settings[action] = table["required"]
    try:
        return build_approval_policy(settings)
    except ApprovalPolicyError as error:
        raise RegistryError(f"{path.name}: {error}") from None
