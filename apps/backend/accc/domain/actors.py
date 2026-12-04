"""Who did something. Stored as a short label in events and the audit log."""

from __future__ import annotations

from dataclasses import dataclass

from accc.domain.enums import Role


@dataclass(frozen=True)
class Actor:
    role: Role
    name: str = ""

    @property
    def label(self) -> str:
        """``operator``, ``agent``, ``system`` or ``worker:<worker id>``."""
        return f"{self.role}:{self.name}" if self.name else str(self.role)


SYSTEM = Actor(Role.SYSTEM)
OPERATOR = Actor(Role.OPERATOR)
AGENT = Actor(Role.AGENT)


def worker(worker_id: str | None) -> Actor:
    return Actor(Role.WORKER, worker_id or "unknown")
