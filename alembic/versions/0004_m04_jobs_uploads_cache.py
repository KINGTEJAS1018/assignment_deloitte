"""0004 add M4 background_jobs, scheduled_jobs, upload_sessions, and response_cache.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16 20:20:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "background_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("job_type", sa.String(128), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="5"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="3"),
        sa.Column("backoff_seconds", sa.Float, nullable=False, server_default="1.0"),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("progress_pct", sa.Integer, nullable=False, server_default="0"),
        sa.Column("result_json", sa.Text, nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_background_jobs_queue", "background_jobs", ["status", "priority", "run_after"])

    op.create_table(
        "scheduled_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(250), nullable=False),
        sa.Column("job_type", sa.String(128), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("timezone", sa.String(100), nullable=False, server_default="UTC"),
        sa.Column("freq", sa.String(32), nullable=False, server_default="once"),
        sa.Column("interval", sa.Integer, nullable=False, server_default="1"),
        sa.Column("missed_policy", sa.String(32), nullable=False, server_default="run_late"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "upload_sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("declared_content_type", sa.String(128), nullable=False, server_default="text/plain"),
        sa.Column("target_rel_path", sa.String(500), nullable=False),
        sa.Column("total_bytes", sa.Integer, nullable=False),
        sa.Column("received_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="uploading"),
        sa.Column("checksum_sha256", sa.String(128), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "response_cache",
        sa.Column("cache_key", sa.String(200), primary_key=True),
        sa.Column("namespace", sa.String(64), nullable=False),
        sa.Column("data_version", sa.Integer, nullable=False, server_default="0"),
        sa.Column("value_json", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("response_cache")
    op.drop_table("upload_sessions")
    op.drop_table("scheduled_jobs")
    op.drop_index("ix_background_jobs_queue", table_name="background_jobs")
    op.drop_table("background_jobs")
