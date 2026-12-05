"""characters: a channel's recurring characters and their versions (Milestone 5)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05 18:11:39

New tables only: nothing existing is copied or rebuilt (ADR-019).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import accc.database.base

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "characters",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("design_project_id", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["channels.id"], name=op.f("fk_characters_channel_id_channels")
        ),
        sa.ForeignKeyConstraint(
            ["design_project_id"],
            ["projects.id"],
            name=op.f("fk_characters_design_project_id_projects"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_characters")),
        sa.UniqueConstraint("channel_id", "slug", name=op.f("uq_characters_channel_id_slug")),
    )
    op.create_index(op.f("ix_characters_channel_id"), "characters", ["channel_id"], unique=False)

    op.create_table(
        "character_versions",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("character_id", sa.String(length=40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("personality", sa.Text(), nullable=False),
        sa.Column("palette", sa.JSON(), nullable=False),
        sa.Column("voice", sa.JSON(), nullable=False),
        sa.Column("relationships", sa.JSON(), nullable=False),
        sa.Column("poses", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("approval_id", sa.String(length=40), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("decided_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.id"],
            name=op.f("fk_character_versions_approval_id_approvals"),
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_character_versions_character_id_characters"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_character_versions")),
        sa.UniqueConstraint(
            "character_id", "version", name=op.f("uq_character_versions_character_id_version")
        ),
    )
    op.create_index(
        op.f("ix_character_versions_character_id"),
        "character_versions",
        ["character_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_character_versions_status"), "character_versions", ["status"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_character_versions_status"), table_name="character_versions")
    op.drop_index(op.f("ix_character_versions_character_id"), table_name="character_versions")
    op.drop_table("character_versions")
    op.drop_index(op.f("ix_characters_channel_id"), table_name="characters")
    op.drop_table("characters")
