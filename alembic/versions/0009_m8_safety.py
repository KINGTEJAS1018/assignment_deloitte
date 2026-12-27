"""M8 safety, approval and tamper-evident audit records."""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("policy_rules", sa.Column("id", sa.String(64), primary_key=True), sa.Column("actor", sa.String(128), nullable=False), sa.Column("action", sa.String(128), nullable=False), sa.Column("effect", sa.String(16), nullable=False), sa.Column("scope_json", sa.Text(), nullable=False), sa.Column("reason", sa.String(500), nullable=False), sa.Column("is_active", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("approval_requests", sa.Column("id", sa.String(64), primary_key=True), sa.Column("actor", sa.String(128), nullable=False), sa.Column("action", sa.String(128), nullable=False), sa.Column("payload_json", sa.Text(), nullable=False), sa.Column("status", sa.String(16), nullable=False), sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("decided_at", sa.DateTime(timezone=True)), sa.Column("decision_reason", sa.String(500)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("audit_records", sa.Column("id", sa.String(64), primary_key=True), sa.Column("sequence", sa.Integer(), nullable=False, unique=True), sa.Column("actor", sa.String(128), nullable=False), sa.Column("action", sa.String(128), nullable=False), sa.Column("decision", sa.String(32), nullable=False), sa.Column("payload_json", sa.Text(), nullable=False), sa.Column("previous_hash", sa.String(64), nullable=False), sa.Column("record_hash", sa.String(64), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))

def downgrade():
    op.drop_table("audit_records")
    op.drop_table("approval_requests")
    op.drop_table("policy_rules")
