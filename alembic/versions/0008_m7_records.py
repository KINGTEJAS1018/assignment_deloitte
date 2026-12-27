"""M7 run metadata and memory event history."""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("m7_records",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_m7_records_owner", "m7_records", ["kind", "owner_id"])

def downgrade():
    op.drop_index("ix_m7_records_owner", table_name="m7_records")
    op.drop_table("m7_records")
