"""0005 add M5 llm_models and llm_usage_records tables.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16 21:55:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_models",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("tier", sa.Integer, nullable=False, server_default="2"),
        sa.Column("input_cost_per_1k", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("output_cost_per_1k", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("api_key_env_var", sa.String(128), nullable=False, server_default="ANTHROPIC_API_KEY"),
        sa.Column("is_enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "llm_usage_records",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("run_id", sa.String(128), nullable=True),
        sa.Column("assistant_name", sa.String(64), nullable=False),
        sa.Column("conversation_id", sa.String(64), nullable=True),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("attempt_number", sa.Integer, nullable=False, server_default="1"),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("selected_reason", sa.String(250), nullable=False, server_default="default"),
        sa.Column("input_json", sa.Text, nullable=False),
        sa.Column("output_text", sa.Text, nullable=False, server_default=""),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_llm_usage_created", "llm_usage_records", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_llm_usage_created", table_name="llm_usage_records")
    op.drop_table("llm_usage_records")
    op.drop_table("llm_models")
