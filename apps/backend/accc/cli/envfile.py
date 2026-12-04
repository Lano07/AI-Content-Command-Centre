"""Create or complete the local ``.env`` file with freshly generated secrets."""

from __future__ import annotations

import os
import re
from pathlib import Path

from accc.config import PLACEHOLDER_SECRET
from accc.security import generate_secret

SECRET_KEYS = ("ACCC_SECRET_KEY", "ACCC_OPERATOR_TOKEN", "ACCC_AGENT_TOKEN", "ACCC_WORKER_TOKEN")
_LINE = re.compile(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$")


def ensure_env_file(home: Path) -> tuple[Path, list[str]]:
    """Make sure ``.env`` exists and every secret has a real value.

    Existing real values are never changed. Returns the path and the names that
    were filled in. The secrets themselves are never printed.
    """
    env_path = home / ".env"
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        example = home / ".env.example"
        lines = example.read_text(encoding="utf-8").splitlines() if example.exists() else []
    filled: list[str] = []
    seen: set[str] = set()
    for index, line in enumerate(lines):
        match = _LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip("'\"")
        seen.add(key)
        if key in SECRET_KEYS and (not value or value == PLACEHOLDER_SECRET):
            lines[index] = f"{key}={generate_secret()}"
            filled.append(key)
    for key in SECRET_KEYS:
        if key not in seen:
            lines.append(f"{key}={generate_secret()}")
            filled.append(key)
    if filled or not env_path.exists():
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        if os.name == "posix":
            env_path.chmod(0o600)
    return env_path, filled
