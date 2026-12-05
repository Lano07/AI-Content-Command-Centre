"""Where YouTube refresh tokens live: the operator's OS credential store (ADR-032).

On Windows that is Windows Credential Manager (through ``keyring``); on macOS the
Keychain; on Linux the Secret Service. Tokens never go into the database, ``.env``, logs,
API responses or the dashboard. Tests use the in-memory store.
"""

from __future__ import annotations

from typing import Protocol

SERVICE = "AI Content Command Centre"


class TokenStoreError(RuntimeError):
    pass


class TokenStore(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str) -> None: ...

    def delete(self, key: str) -> None: ...


class KeyringStore:
    """The system credential store, through the ``keyring`` package."""

    def __init__(self, service: str = SERVICE) -> None:
        self.service = service

    def _keyring(self):  # type: ignore[no-untyped-def]
        import keyring
        from keyring.backends.fail import Keyring as Unavailable

        if isinstance(keyring.get_keyring(), Unavailable):
            raise TokenStoreError(
                "no system credential store is available (on Windows it is Windows Credential "
                "Manager); YouTube sign-in needs one"
            )
        return keyring

    def get(self, key: str) -> str | None:
        try:
            return self._keyring().get_password(self.service, key)  # type: ignore[no-any-return]
        except TokenStoreError:
            raise
        except Exception as error:  # the backends raise their own types
            raise TokenStoreError(f"the credential store could not be read: {error}") from None

    def set(self, key: str, value: str) -> None:
        try:
            self._keyring().set_password(self.service, key, value)
        except TokenStoreError:
            raise
        except Exception as error:
            raise TokenStoreError(f"the credential store could not be written: {error}") from None

    def delete(self, key: str) -> None:
        try:
            self._keyring().delete_password(self.service, key)
        except TokenStoreError:
            raise
        except Exception:  # already gone
            return


class MemoryStore:
    """For tests: tokens kept in this process only."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


def token_key(channel_id: str) -> str:
    """The credential's name: one refresh token per command-centre channel."""
    return f"youtube-refresh-token:{channel_id}"
