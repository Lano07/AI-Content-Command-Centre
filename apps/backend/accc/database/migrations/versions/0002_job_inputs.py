"""job inputs: input rules on workflows and input files on jobs

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04 12:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ALTER TABLE ... ADD COLUMN: SQLite adds the column in place, and existing rows
    # get an empty list. Batch mode ("copy and move") would have to drop the workflows
    # table, which the foreign keys forbid once jobs refer to it.
    for table in ("workflows", "jobs"):
        op.add_column(
            table, sa.Column("inputs", sa.JSON(), server_default=sa.text("'[]'"), nullable=False)
        )


def downgrade() -> None:
    # SQLite 3.35+ drops a column in place (Python 3.11+ ships a newer SQLite).
    op.execute("ALTER TABLE jobs DROP COLUMN inputs")
    op.execute("ALTER TABLE workflows DROP COLUMN inputs")
