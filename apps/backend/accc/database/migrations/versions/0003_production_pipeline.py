"""production pipeline: AI Studio requests, sources, scripts, storyboards, productions,
editorial reviews and the creative library

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04 20:06:51

New tables only: nothing existing is copied or rebuilt (ADR-019).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import accc.database.base

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "library_items",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("filename", sa.String(length=128), nullable=False),
        sa.Column("stored_path", sa.Text(), nullable=False),
        sa.Column("media_type", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("licence", sa.String(length=120), nullable=False),
        sa.Column("commercial_use", sa.String(length=32), nullable=False),
        sa.Column("attribution", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("author", sa.String(length=200), nullable=False),
        sa.Column("verified_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_items")),
    )
    op.create_table(
        "requests",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("decided_by", sa.String(length=80), nullable=True),
        sa.Column("decided_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["channels.id"], name=op.f("fk_requests_channel_id_channels")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_requests_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requests")),
    )
    op.create_index(op.f("ix_requests_channel_id"), "requests", ["channel_id"], unique=False)
    op.create_index(op.f("ix_requests_project_id"), "requests", ["project_id"], unique=False)
    op.create_index(op.f("ix_requests_status"), "requests", ["status"], unique=False)

    op.create_table(
        "sources",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("publisher", sa.String(length=200), nullable=False),
        sa.Column("accessed_on", sa.Date(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_sources_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
    )
    op.create_index(op.f("ix_sources_project_id"), "sources", ["project_id"], unique=False)

    op.create_table(
        "scripts",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("claims", sa.JSON(), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("estimated_seconds", sa.Double(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("approval_id", sa.String(length=40), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("decided_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approvals.id"], name=op.f("fk_scripts_approval_id_approvals")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_scripts_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scripts")),
        sa.UniqueConstraint("project_id", "version", name=op.f("uq_scripts_project_id_version")),
    )
    op.create_index(op.f("ix_scripts_project_id"), "scripts", ["project_id"], unique=False)
    op.create_index(op.f("ix_scripts_status"), "scripts", ["status"], unique=False)

    op.create_table(
        "storyboards",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("script_id", sa.String(length=40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("style", sa.Text(), nullable=False),
        sa.Column("negative_prompt", sa.Text(), nullable=False),
        sa.Column("scenes", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("approval_id", sa.String(length=40), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("decided_at", accc.database.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approvals.id"], name=op.f("fk_storyboards_approval_id_approvals")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_storyboards_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["script_id"], ["scripts.id"], name=op.f("fk_storyboards_script_id_scripts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storyboards")),
        sa.UniqueConstraint(
            "project_id", "version", name=op.f("uq_storyboards_project_id_version")
        ),
    )
    op.create_index(op.f("ix_storyboards_project_id"), "storyboards", ["project_id"], unique=False)
    op.create_index(op.f("ix_storyboards_status"), "storyboards", ["status"], unique=False)

    op.create_table(
        "editorial_reviews",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("asset_id", sa.String(length=40), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("synthetic_media", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["assets.id"], name=op.f("fk_editorial_reviews_asset_id_assets")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_editorial_reviews_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_editorial_reviews")),
        sa.UniqueConstraint("asset_id", name=op.f("uq_editorial_reviews_asset_id")),
    )
    op.create_index(
        op.f("ix_editorial_reviews_project_id"), "editorial_reviews", ["project_id"], unique=False
    )

    op.create_table(
        "productions",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.String(length=40), nullable=False),
        sa.Column("storyboard_id", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("image_source", sa.String(length=16), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("narration_job_id", sa.String(length=40), nullable=True),
        sa.Column("image_job_ids", sa.JSON(), nullable=False),
        sa.Column("render_job_id", sa.String(length=40), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", accc.database.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["narration_job_id"], ["jobs.id"], name=op.f("fk_productions_narration_job_id_jobs")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_productions_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["render_job_id"], ["jobs.id"], name=op.f("fk_productions_render_job_id_jobs")
        ),
        sa.ForeignKeyConstraint(
            ["storyboard_id"],
            ["storyboards.id"],
            name=op.f("fk_productions_storyboard_id_storyboards"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_productions")),
    )
    op.create_index(op.f("ix_productions_project_id"), "productions", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_productions_storyboard_id"), "productions", ["storyboard_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_productions_storyboard_id"), table_name="productions")
    op.drop_index(op.f("ix_productions_project_id"), table_name="productions")

    op.drop_table("productions")
    op.drop_index(op.f("ix_editorial_reviews_project_id"), table_name="editorial_reviews")

    op.drop_table("editorial_reviews")
    op.drop_index(op.f("ix_storyboards_status"), table_name="storyboards")
    op.drop_index(op.f("ix_storyboards_project_id"), table_name="storyboards")

    op.drop_table("storyboards")
    op.drop_index(op.f("ix_scripts_status"), table_name="scripts")
    op.drop_index(op.f("ix_scripts_project_id"), table_name="scripts")

    op.drop_table("scripts")
    op.drop_index(op.f("ix_sources_project_id"), table_name="sources")

    op.drop_table("sources")
    op.drop_index(op.f("ix_requests_status"), table_name="requests")
    op.drop_index(op.f("ix_requests_project_id"), table_name="requests")
    op.drop_index(op.f("ix_requests_channel_id"), table_name="requests")

    op.drop_table("requests")
    op.drop_table("library_items")
