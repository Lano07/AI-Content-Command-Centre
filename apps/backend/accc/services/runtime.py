"""Everything a running command centre needs, created once at startup."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime

from accc import timeutil
from accc.config import Settings
from accc.database.session import Database
from accc.domain.approvals import ApprovalPolicy, build_approval_policy
from accc.services.tokens import KeyringStore, TokenStore
from accc.services.youtube import Google
from accc.services.youtube_signin import SignIns


@dataclass
class Runtime:
    settings: Settings
    db: Database
    approval_policy: ApprovalPolicy = field(default_factory=build_approval_policy)
    started_at: datetime = field(default_factory=timeutil.utcnow)
    # YouTube (Milestone 6): where refresh tokens are kept, how Google is reached, and the
    # sign-ins the operator has started but not finished (in memory only).
    tokens: TokenStore = field(default_factory=KeyringStore)
    google: Google = field(default_factory=Google)
    sign_ins: SignIns = field(default_factory=SignIns)
    # Set when the server shuts down, so a running upload stops between chunks.
    stopping: threading.Event = field(default_factory=threading.Event)

    def close(self) -> None:
        self.stopping.set()
        self.db.dispose()
