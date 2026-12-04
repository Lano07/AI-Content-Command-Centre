"""Alembic environment. Normally driven from code by accc.database.migrate.

Autogenerate a new migration (after changing models.py):
    uv run alembic -c apps/backend/alembic.ini revision --autogenerate -m "describe change"
"""

from __future__ import annotations

from alembic import context
from sqlalchemy.engine import Connection

from accc.database import models  # noqa: F401  (registers the tables on Base.metadata)
from accc.database.base import Base
from accc.database.session import create_db_engine

config = context.config
target_metadata = Base.metadata


def _configure(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite cannot ALTER most things; batch mode rebuilds tables
        compare_type=True,
    )


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure(connection)
        with context.begin_transaction():
            context.run_migrations()
        return
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        from accc.config import get_settings

        url = get_settings().sqlalchemy_url
    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            _configure(connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
