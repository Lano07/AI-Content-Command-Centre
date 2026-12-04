"""Engine and session setup for SQLite.

SQLite settings, and why:
- ``foreign_keys=ON``: SQLite ignores foreign keys unless asked.
- ``journal_mode=WAL``: readers never block the writer (dashboard + workers + API).
- ``busy_timeout``: wait for a lock instead of failing immediately.
- ``BEGIN IMMEDIATE`` for write sessions: take the write lock at the start of
  the transaction, so two workers can never claim the same job and a
  read-then-write never fails half way with "database is locked".

The database file must be on a local disk. Cloud-synced folders (Google Drive,
OneDrive, Dropbox) can corrupt SQLite files; ``accc doctor`` checks this.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

BUSY_TIMEOUT_MS = 30_000


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    if make_url(url).get_backend_name() != "sqlite":
        raise ValueError("only SQLite is supported in this version")
    engine = create_engine(
        url,
        echo=echo,
        connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_MS / 1000},
    )
    _configure_sqlite(engine)
    return engine


def _configure_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: Any, _record: Any) -> None:
        # Disable the sqlite3 module's own transaction handling; SQLAlchemy emits BEGIN below.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(connection: Any) -> None:
        mode = connection.get_execution_options().get("sqlite_begin", "DEFERRED")
        if mode not in {"DEFERRED", "IMMEDIATE"}:
            raise ValueError(f"unsupported sqlite_begin mode {mode!r}")
        connection.exec_driver_sql(f"BEGIN {mode}")


def database_file(url: str) -> Path | None:
    """The database file behind a SQLite URL (``None`` for in-memory databases)."""
    database = make_url(url).database
    if not database or database == ":memory:":
        return None
    return Path(database)


class Database:
    """Owns the engine and hands out read and write sessions.

    Use ``with db.read() as s:`` for queries and ``with db.write() as s:`` for
    changes. Both commit on success and roll back on error.
    """

    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.url = url
        self.engine = create_db_engine(url, echo=echo)
        self._read = sessionmaker(self.engine, expire_on_commit=False)
        self._write = sessionmaker(
            self.engine.execution_options(sqlite_begin="IMMEDIATE"), expire_on_commit=False
        )

    @contextmanager
    def read(self) -> Iterator[Session]:
        with self._read() as session, session.begin():
            yield session

    @contextmanager
    def write(self) -> Iterator[Session]:
        with self._write() as session, session.begin():
            yield session

    def dispose(self) -> None:
        self.engine.dispose()
