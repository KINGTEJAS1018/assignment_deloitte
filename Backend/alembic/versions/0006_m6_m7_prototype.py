"""0006 add minimal M6 knowledge_chunks and M7 langgraph_checkpoints tables.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17 00:15:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("file_path", sa.String(500), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("vector_json", sa.Text, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_knowledge_chunks_path", "knowledge_chunks", ["file_path"])

    op.create_table(
        "langgraph_checkpoints",
        sa.Column("thread_id", sa.String(128), primary_key=True),
        sa.Column("checkpoint_ns", sa.String(128), primary_key=True),
        sa.Column("checkpoint_id", sa.String(128), primary_key=True),
        sa.Column("parent_checkpoint_id", sa.String(128), nullable=True),
        sa.Column("type_tag", sa.String(64), nullable=False),
        sa.Column("checkpoint_blob", sa.LargeBinary, nullable=False),
        sa.Column("metadata_blob", sa.LargeBinary, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "langgraph_writes",
        sa.Column("thread_id", sa.String(128), primary_key=True),
        sa.Column("checkpoint_ns", sa.String(128), primary_key=True),
        sa.Column("checkpoint_id", sa.String(128), primary_key=True),
        sa.Column("task_id", sa.String(128), primary_key=True),
        sa.Column("idx", sa.Integer, primary_key=True),
        sa.Column("channel", sa.String(128), nullable=False),
        sa.Column("type_tag", sa.String(64), nullable=False),
        sa.Column("value_blob", sa.LargeBinary, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("langgraph_writes")
    op.drop_table("langgraph_checkpoints")
    op.drop_index("ix_knowledge_chunks_path", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")
