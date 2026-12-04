"""Everything a running command centre needs, created once at startup."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from accc import timeutil
from accc.config import Settings
from accc.database.session import Database
from accc.domain.approvals import ApprovalPolicy, build_approval_policy


@dataclass
class Runtime:
    settings: Settings
    db: Database
    approval_policy: ApprovalPolicy = field(default_factory=build_approval_policy)
    started_at: datetime = field(default_factory=timeutil.utcnow)

    def close(self) -> None:
        self.db.dispose()
