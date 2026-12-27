"""M10 quality evaluation results table for prompt version comparisons."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quality_eval_results",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("request_type", sa.String(128), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("notes", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_quality_eval_group", "quality_eval_results", ["request_type", "prompt_version"])


def downgrade() -> None:
    op.drop_index("ix_quality_eval_group", table_name="quality_eval_results")
    op.drop_table("quality_eval_results")
