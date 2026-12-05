"""publishing: YouTube connections and private uploads

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-05 12:21:40

New tables only: nothing existing is copied or rebuilt (ADR-019). Refresh tokens are not
stored in the database; they live in the operator's system credential store (ADR-032).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import accc.database.base

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "youtube_accounts",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("youtube_channel_id", sa.String(length=64), nullable=False),
        sa.Column("youtube_title", sa.String(length=200), nullable=False),
        sa.Column("youtube_handle", sa.String(length=200), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("status_message", sa.Text(), nullable=False),
        sa.Column("connected_by", sa.String(length=80), nullable=False),
        sa.Column("connected_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("last_used_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["channels.id"], name=op.f("fk_youtube_accounts_channel_id_channels")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_youtube_accounts")),
        sa.UniqueConstraint("channel_id", name=op.f("uq_youtube_accounts_channel_id")),
    )
    op.create_table(
        "uploads",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("asset_id", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False),
        sa.Column("made_for_kids", sa.Boolean(), nullable=False),
        sa.Column("synthetic_media", sa.Boolean(), nullable=False),
        sa.Column("privacy", sa.String(length=16), nullable=False),
        sa.Column("youtube_channel_id", sa.String(length=64), nullable=False),
        sa.Column("youtube_title", sa.String(length=200), nullable=False),
        sa.Column("approval_id", sa.String(length=40), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("bytes_sent", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("started_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("finished_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("youtube_video_id", sa.String(length=32), nullable=True),
        sa.Column("youtube_state", sa.JSON(), nullable=False),
        sa.Column("checked_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approvals.id"], name=op.f("fk_uploads_approval_id_approvals")
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["assets.id"], name=op.f("fk_uploads_asset_id_assets")
        ),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["channels.id"], name=op.f("fk_uploads_channel_id_channels")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_uploads_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
    )
    op.create_index(op.f("ix_uploads_asset_id"), "uploads", ["asset_id"], unique=False)
    op.create_index(op.f("ix_uploads_channel_id"), "uploads", ["channel_id"], unique=False)
    op.create_index(op.f("ix_uploads_project_id"), "uploads", ["project_id"], unique=False)
    op.create_index(op.f("ix_uploads_status"), "uploads", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_uploads_status"), table_name="uploads")
    op.drop_index(op.f("ix_uploads_project_id"), table_name="uploads")
    op.drop_index(op.f("ix_uploads_channel_id"), table_name="uploads")
    op.drop_index(op.f("ix_uploads_asset_id"), table_name="uploads")
    op.drop_table("uploads")
    op.drop_table("youtube_accounts")
