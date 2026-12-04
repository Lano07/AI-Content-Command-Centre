"""Migrations, SQLite settings and start-up checks."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text

from accc.config import Settings
from accc.database.base import Base
from accc.database.migrate import (
    KEEP_BACKUPS,
    alembic_config,
    backup_database,
    current_revision,
    head_revision,
    upgrade,
)
from accc.database.session import Database, database_file
from accc.services.bootstrap import StartupError, build_runtime

TABLES = {
    "channels",
    "projects",
    "providers",
    "models",
    "workflows",
    "jobs",
    "job_events",
    "approvals",
    "assets",
    "audit_events",
    "workers",
}


@pytest.fixture
def db(settings: Settings):  # type: ignore[no-untyped-def]
    settings.ensure_directories()
    database = Database(settings.sqlalchemy_url)
    yield database
    database.dispose()


def test_migrations_create_exactly_the_models(db: Database, settings: Settings) -> None:
    result = upgrade(db.engine, settings.backups_path)
    assert result.previous is None
    assert result.current == head_revision()
    assert result.backup is None  # nothing to back up yet
    assert set(inspect(db.engine).get_table_names()) >= TABLES
    with db.engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == []


def test_upgrade_is_idempotent_and_reversible(db: Database, settings: Settings) -> None:
    assert upgrade(db.engine, settings.backups_path).changed
    assert not upgrade(db.engine, settings.backups_path).changed
    config = alembic_config(settings.sqlalchemy_url)
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    assert current_revision(db.engine) is None
    assert not TABLES & set(inspect(db.engine).get_table_names())
    assert upgrade(db.engine, settings.backups_path).current == head_revision()


def test_backups_are_complete_copies(db: Database, settings: Settings) -> None:
    upgrade(db.engine, settings.backups_path)
    path = database_file(settings.sqlalchemy_url)
    assert path is not None
    backups = [backup_database(path, settings.backups_path, f"test{i}") for i in range(12)]
    remaining = sorted(settings.backups_path.glob("accc-*.db"))
    assert len(remaining) == KEEP_BACKUPS
    assert backups[-1] in remaining
    with closing(sqlite3.connect(backups[-1])) as copy:
        names = {row[0] for row in copy.execute("SELECT name FROM sqlite_master")}
    assert names >= TABLES


def test_sqlite_settings(db: Database, settings: Settings) -> None:
    upgrade(db.engine, settings.backups_path)
    with db.read() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert session.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert session.execute(text("PRAGMA busy_timeout")).scalar() == 30_000


def test_write_sessions_hold_the_write_lock_from_the_start(
    db: Database, settings: Settings
) -> None:
    """BEGIN IMMEDIATE: two writers (e.g. two workers claiming) can never interleave."""
    upgrade(db.engine, settings.backups_path)
    path = database_file(settings.sqlalchemy_url)
    with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as other:
        with db.read() as session:
            session.execute(text("SELECT 1"))
            other.execute("BEGIN IMMEDIATE")  # a reader does not block a writer (WAL)
            other.execute("ROLLBACK")
        with db.write() as session:
            session.execute(text("SELECT 1"))  # nothing written yet, lock already taken
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")


def test_foreign_keys_are_enforced(db: Database, settings: Settings) -> None:
    upgrade(db.engine, settings.backups_path)
    with pytest.raises(Exception, match="FOREIGN KEY"), db.write() as session:
        session.execute(
            text(
                "INSERT INTO projects (id, channel_id, title, format, status, brief, created_by,"
                " created_at, updated_at) VALUES ('prj_x', 'chn_missing', 't', 'short', 'draft',"
                " '', 'agent', '2026-01-01', '2026-01-01')"
            )
        )


def test_start_up_refuses_an_outdated_database(settings: Settings) -> None:
    with pytest.raises(StartupError, match="accc db upgrade"):
        build_runtime(settings)


def test_start_up_refuses_placeholder_secrets(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(StartupError, match="ACCC_OPERATOR_TOKEN is not set"):
        build_runtime(make_settings(operator_token="change-me"))


def _fill_row(connection, table: str, values: dict[str, object]) -> None:  # type: ignore[no-untyped-def]
    """Insert a row, giving every other required column a placeholder value."""
    row = dict(values)
    for _, name, kind, notnull, default, _pk in connection.exec_driver_sql(
        f"PRAGMA table_info({table})"
    ):
        if name in row or not notnull or default is not None:
            continue
        kind = kind.upper()
        if "INT" in kind or "BOOL" in kind:
            row[name] = 0
        elif "JSON" in kind:
            row[name] = "{}"
        elif "DATE" in kind:
            row[name] = "2026-12-01 00:00:00.000000"
        else:
            row[name] = "x"
    columns = ", ".join(row)
    marks = ", ".join(f":{c}" for c in row)
    # Table and column names come from this test and the schema; values are bound parameters.
    connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({marks})"), row)  # noqa: S608


def test_upgrading_a_milestone_1_database_keeps_its_rows(db: Database, settings: Settings) -> None:
    config = alembic_config(settings.sqlalchemy_url)
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
    with db.engine.begin() as connection:
        _fill_row(connection, "channels", {"id": "chn_1", "slug": "one"})
        _fill_row(connection, "projects", {"id": "prj_1", "channel_id": "chn_1"})
        _fill_row(connection, "providers", {"id": "mock"})
        _fill_row(connection, "workflows", {"id": "mock.placeholder-image@1", "version": 1})
        _fill_row(
            connection,
            "jobs",
            {
                "id": "job_1",
                "project_id": "prj_1",
                "workflow_id": "mock.placeholder-image@1",
                "provider_id": "mock",
            },
        )
    result = upgrade(db.engine, settings.backups_path)
    assert (result.previous, result.current) == ("0001", head_revision())
    assert result.backup is not None  # existing data is backed up before the change
    with db.engine.connect() as connection:
        assert connection.execute(text("SELECT inputs FROM jobs WHERE id='job_1'")).scalar() == "[]"
        workflow_inputs = connection.execute(text("SELECT inputs FROM workflows")).scalar()
        assert workflow_inputs == "[]"
