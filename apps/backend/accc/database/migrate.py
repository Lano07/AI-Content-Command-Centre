"""Run Alembic migrations from code, with an automatic backup first.

``accc serve`` and ``accc db upgrade`` call ``upgrade()``. Before changing an
existing database it is copied to ``data/backups/`` using SQLite's online
backup API (safe even while the file is open), and the newest backups are kept.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

from accc import timeutil
from accc.database.session import database_file

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
KEEP_BACKUPS = 10


@dataclass(frozen=True)
class UpgradeResult:
    previous: str | None
    current: str | None
    backup: Path | None

    @property
    def changed(self) -> bool:
        return self.previous != self.current


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser treats '%' specially.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def head_revision() -> str | None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    return script.get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def backup_database(db_path: Path, backups_dir: Path, label: str) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = timeutil.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    target = backups_dir / f"accc-{stamp}-{label}.db"
    with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(target)) as dest:
        source.backup(dest)
    _prune_backups(backups_dir)
    return target


def _prune_backups(backups_dir: Path) -> None:
    backups = sorted(backups_dir.glob("accc-*.db"))
    for old in backups[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)


def upgrade(engine: Engine, backups_dir: Path, *, backup: bool = True) -> UpgradeResult:
    """Bring the database to the latest schema. Returns what changed."""
    previous = current_revision(engine)
    head = head_revision()
    backup_path = None
    if previous == head:
        return UpgradeResult(previous, previous, None)
    db_path = database_file(str(engine.url))
    if backup and previous is not None and db_path is not None and db_path.exists():
        backup_path = backup_database(db_path, backups_dir, f"before-{head}")
    config = alembic_config(str(engine.url))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    return UpgradeResult(previous, current_revision(engine), backup_path)
