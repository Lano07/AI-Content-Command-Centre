"""Connecting a channel to YouTube, and disconnecting it (ADR-031).

Only the operator connects or disconnects: starting the sign-in is an operator-only action,
and the consent itself happens on Google's page, in the operator's own browser. The agent
can see which channels are connected, never a token.

Network calls to Google happen outside database transactions, so a slow Google never holds
the database's write lock.
"""

from __future__ import annotations

import logging
import time

import httpx2
from sqlalchemy import select
from sqlalchemy.orm import Session

from accc import timeutil
from accc.config import Settings
from accc.database.models import YouTubeAccount
from accc.domain.actors import Actor
from accc.domain.approvals import can_decide
from accc.domain.enums import YouTubeAccountStatus
from accc.domain.publishing import CATEGORIES
from accc.ids import new_id
from accc.schemas.publishing import CategoryOut, YouTubeAccountOut, YouTubeStatusOut
from accc.services import audit
from accc.services.channels import get_channel
from accc.services.errors import Conflict, Forbidden, Invalid, NotFound
from accc.services.runtime import Runtime
from accc.services.tokens import TokenStoreError, token_key
from accc.services.youtube import (
    SCOPES,
    Grant,
    OAuthClient,
    YouTubeError,
    authorization_url,
    exchange_code,
    my_channel,
    pkce_pair,
    refresh_access,
    revoke,
)

log = logging.getLogger("accc.youtube")

#: What the dashboard is told after a sign-in, in the address it lands on (``?youtube=...``).
OUTCOMES = ("connected", "denied", "expired", "failed", "no_channel", "no_credential_store")


def oauth_client(settings: Settings) -> OAuthClient:
    if not settings.youtube_configured or settings.youtube_client_secret is None:
        raise Conflict(
            "YouTube is not set up yet: put your Google OAuth client's ID and secret in .env "
            "as ACCC_YOUTUBE_CLIENT_ID and ACCC_YOUTUBE_CLIENT_SECRET (docs/youtube-setup.md), "
            "then restart the command centre",
            code="youtube_not_configured",
        )
    return OAuthClient(
        client_id=str(settings.youtube_client_id),
        client_secret=settings.youtube_client_secret.get_secret_value(),
    )


def account_for_channel(session: Session, channel_id: str) -> YouTubeAccount | None:
    return session.scalar(select(YouTubeAccount).where(YouTubeAccount.channel_id == channel_id))


def status(session: Session, runtime: Runtime) -> YouTubeStatusOut:
    accounts = session.scalars(select(YouTubeAccount).order_by(YouTubeAccount.connected_at))
    return YouTubeStatusOut(
        configured=runtime.settings.youtube_configured,
        redirect_uri=runtime.settings.youtube_redirect_uri,
        scopes=list(SCOPES),
        categories=[CategoryOut(id=key, name=name) for key, name in CATEGORIES.items()],
        accounts=[YouTubeAccountOut.model_validate(account) for account in accounts],
    )


def start_sign_in(runtime: Runtime, actor: Actor, channel_id: str) -> str:
    """Begin connecting ``channel_id``: returns Google's consent page for the browser."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator connects accounts", code="operator_only")
    client = oauth_client(runtime.settings)
    with runtime.db.write() as session:
        channel = get_channel(session, channel_id)
        if channel.archived_at is not None:
            raise Invalid(f"channel '{channel.name}' is archived")
        audit.record(session, actor, "youtube.sign_in_started", "channel", channel.id)
    verifier, challenge = pkce_pair()
    redirect_uri = runtime.settings.youtube_redirect_uri
    state = runtime.sign_ins.start(channel_id, verifier, redirect_uri, actor.label)
    return authorization_url(
        runtime.google.endpoints, client.client_id, redirect_uri, state, challenge
    )


def finish_sign_in(
    runtime: Runtime, state: str, code: str | None, error: str | None
) -> tuple[str, str]:
    """Complete a sign-in when Google sends the browser back. Returns (outcome, channel id).

    Only a state this server handed out, unused and under ten minutes old, does anything.
    """
    pending = runtime.sign_ins.finish(state)
    if pending is None:
        return "expired", ""
    channel_id = pending.channel_id
    if error or not code:
        outcome = "denied" if error == "access_denied" else "failed"
        _note(runtime, pending.started_by, "youtube.sign_in_" + outcome, channel_id, error or "")
        return outcome, channel_id
    try:
        client = oauth_client(runtime.settings)
        with runtime.google.client() as http:
            endpoints = runtime.google.endpoints
            grant = exchange_code(
                http, endpoints, client, code, pending.verifier, pending.redirect_uri
            )
            channel = my_channel(http, endpoints, grant.access_token)
        assert grant.refresh_token  # exchange_code refuses a grant without one
        runtime.tokens.set(token_key(channel_id), grant.refresh_token)
    except YouTubeError as failure:
        log.warning("YouTube sign-in for channel %s failed: %s", channel_id, failure.message)
        outcome = "no_channel" if failure.code == "no_channel" else "failed"
        _note(runtime, pending.started_by, "youtube.sign_in_failed", channel_id, failure.message)
        return outcome, channel_id
    except TokenStoreError as failure:
        log.warning("YouTube sign-in for channel %s: %s", channel_id, failure)
        _note(runtime, pending.started_by, "youtube.sign_in_failed", channel_id, str(failure))
        return "no_credential_store", channel_id
    except Conflict as failure:  # not configured any more (the .env changed meanwhile)
        _note(runtime, pending.started_by, "youtube.sign_in_failed", channel_id, failure.message)
        return "failed", channel_id
    with runtime.db.write() as session:
        account = account_for_channel(session, channel_id)
        if account is None:
            account = YouTubeAccount(id=new_id("yta"), channel_id=channel_id)
            session.add(account)
        previous = account.youtube_channel_id
        account.youtube_channel_id = channel.id
        account.youtube_title = channel.title
        account.youtube_handle = channel.custom_url
        account.scopes = list(grant.scopes or SCOPES)
        account.status = YouTubeAccountStatus.CONNECTED
        account.status_message = ""
        account.connected_by = pending.started_by
        account.connected_at = timeutil.utcnow()
        audit.record(
            session,
            pending.started_by,
            "youtube.connected",
            "channel",
            channel_id,
            {
                "youtube_channel_id": channel.id,
                "youtube_title": channel.title,
                "replaced": previous if previous and previous != channel.id else None,
                "scopes": account.scopes,
            },
        )
    return "connected", channel_id


def disconnect(runtime: Runtime, actor: Actor, channel_id: str) -> None:
    """Withdraw the sign-in at Google (best effort), forget the token, remove the record."""
    if not can_decide(actor.role):
        raise Forbidden("only the operator disconnects accounts", code="operator_only")
    with runtime.db.read() as session:
        if account_for_channel(session, channel_id) is None:
            raise NotFound("this channel is not connected to YouTube")
    key = token_key(channel_id)
    revoked = False
    try:
        token = runtime.tokens.get(key)
        if token:
            with runtime.google.client() as http:
                revoke(http, runtime.google.endpoints, token)
            revoked = True
        runtime.tokens.delete(key)
    except TokenStoreError as failure:
        raise Conflict(str(failure), code="no_credential_store") from None
    except (YouTubeError, OSError) as failure:
        # Google may be unreachable, or the grant already gone: forget the token anyway.
        log.warning("could not withdraw the YouTube sign-in at Google: %s", failure)
        runtime.tokens.delete(key)
    with runtime.db.write() as session:
        account = account_for_channel(session, channel_id)
        if account is not None:
            audit.record(
                session,
                actor,
                "youtube.disconnected",
                "channel",
                channel_id,
                {"youtube_channel_id": account.youtube_channel_id, "revoked_at_google": revoked},
            )
            session.delete(account)


class AccessToken:
    """A YouTube access token for one channel, renewed from its refresh token when needed."""

    def __init__(self, runtime: Runtime, channel_id: str, http: httpx2.Client) -> None:
        self._runtime = runtime
        self._channel_id = channel_id
        self._http = http
        self._value = ""
        self._renew_at = 0.0

    def __call__(self) -> str:
        if not self._value or time.monotonic() >= self._renew_at:
            grant = self._renew()
            self._value = grant.access_token
            self._renew_at = time.monotonic() + max(60, grant.expires_in - 120)
        return self._value

    def _renew(self) -> Grant:
        refresh = self._runtime.tokens.get(token_key(self._channel_id))
        if not refresh:
            raise YouTubeError(
                "no YouTube sign-in is stored for this channel; connect it again",
                code="reconnect_needed",
            )
        client = oauth_client(self._runtime.settings)
        return refresh_access(self._http, self._runtime.google.endpoints, client, refresh)


def mark_reconnect_needed(runtime: Runtime, channel_id: str, message: str) -> None:
    with runtime.db.write() as session:
        account = account_for_channel(session, channel_id)
        if account is not None and account.status != YouTubeAccountStatus.RECONNECT_NEEDED:
            account.status = YouTubeAccountStatus.RECONNECT_NEEDED
            account.status_message = message[:500]
            audit.record(
                session,
                "system",
                "youtube.reconnect_needed",
                "channel",
                channel_id,
                {"message": message[:500]},
            )


def _note(runtime: Runtime, actor: str, action: str, channel_id: str, message: str) -> None:
    with runtime.db.write() as session:
        audit.record(session, actor, action, "channel", channel_id, {"message": message[:500]})
