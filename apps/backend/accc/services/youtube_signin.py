"""Google sign-ins the operator has started and not yet finished (ADR-031).

Each sign-in gets a random ``state`` that Google hands back with the browser. The state is
kept in memory only, used once, and forgotten after ten minutes, so the unauthenticated
callback can only complete a sign-in the operator started in the dashboard. The PKCE
verifier stays here too: it never leaves this process except to Google's token endpoint.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

LIFETIME_SECONDS = 600.0
MAX_PENDING = 20


@dataclass(frozen=True)
class PendingSignIn:
    channel_id: str
    verifier: str = field(repr=False)
    redirect_uri: str
    started_by: str
    started_at: float


class SignIns:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._pending: dict[str, PendingSignIn] = {}
        self._lock = threading.Lock()

    def start(self, channel_id: str, verifier: str, redirect_uri: str, started_by: str) -> str:
        """Remember a new sign-in; returns its state."""
        state = secrets.token_urlsafe(32)
        pending = PendingSignIn(channel_id, verifier, redirect_uri, started_by, self._clock())
        with self._lock:
            self._forget_expired()
            while len(self._pending) >= MAX_PENDING:
                self._pending.pop(next(iter(self._pending)))  # the oldest goes first
            self._pending[state] = pending
        return state

    def finish(self, state: str) -> PendingSignIn | None:
        """The sign-in this state belongs to, removed so it cannot be used twice."""
        with self._lock:
            self._forget_expired()
            return self._pending.pop(state, None)

    def _forget_expired(self) -> None:
        now = self._clock()
        for state in [s for s, p in self._pending.items() if now - p.started_at > LIFETIME_SECONDS]:
            del self._pending[state]
