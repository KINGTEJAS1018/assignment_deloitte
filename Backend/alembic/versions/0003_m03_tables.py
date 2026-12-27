"""0003 add M3 recurrence, idempotency_records, and hook_deliveries.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 02:22:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("recurrence_json", sa.Text, nullable=True))
    op.add_column("events", sa.Column("exdates_json", sa.Text, nullable=False, server_default="[]"))
    op.add_column("events", sa.Column("overrides_json", sa.Text, nullable=False, server_default="{}"))

    op.create_table(
        "idempotency_records",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("request_hash", sa.String(128), nullable=False),
        sa.Column("status_code", sa.Integer, nullable=False),
        sa.Column("response_json", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "hook_deliveries",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("hook_name", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text, nullable=False, server_default=""),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("hook_deliveries")
    op.drop_table("idempotency_records")
    with op.batch_alter_table("events") as batch_op:
        batch_op.drop_column("overrides_json")
        batch_op.drop_column("exdates_json")
        batch_op.drop_column("recurrence_json")
