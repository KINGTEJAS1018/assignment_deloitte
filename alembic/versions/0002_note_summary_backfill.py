"""0002 add notes.summary column and backfill existing rows.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16 02:21:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notes", sa.Column("summary", sa.Text, nullable=True))

    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, content FROM notes WHERE summary IS NULL")).fetchall()
    for note_id, content in rows:
        first_line = (content or "").strip().splitlines()[0] if (content or "").strip() else ""
        conn.execute(
            sa.text("UPDATE notes SET summary = :summary WHERE id = :id"),
            {"summary": first_line[:120], "id": note_id},
        )


def downgrade() -> None:
    with op.batch_alter_table("notes") as batch_op:
        batch_op.drop_column("summary")
