"""Registries loaded from version-controlled files.

- ``config/providers.toml``: providers (where jobs run) and models (with licences).
- ``config/approval-policy.toml``: which actions need the operator's approval.
- ``workflows/**/*.json``: immutable, versioned workflow definitions.

The files are the source of truth for *facts*; the database keeps the operator's
decisions (for example whether a provider is enabled) and the history.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


class RegistryError(Exception):
    """A registry file is invalid or conflicts with what is already registered."""


def canonical_checksum(data: Any) -> str:
    """sha256 of canonical JSON, so formatting changes never count as content changes."""
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
