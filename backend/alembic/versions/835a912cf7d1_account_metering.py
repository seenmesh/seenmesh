"""Account policy and durable, independently settled usage reservations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "835a912cf7d1"
down_revision = "7daef9182c36"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("account_policies",
        sa.Column("account_id", sa.Uuid(), primary_key=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("limits", JSONB(), nullable=False),
        sa.CheckConstraint("ends_at > starts_at"))
    op.create_table("usage_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid()), sa.Column("job_id", sa.Uuid()),
        sa.Column("metric", sa.String(40), nullable=False),
        sa.Column("operation", sa.String(100)),
        sa.Column("reserved", sa.BigInteger(), nullable=False),
        sa.Column("actual", sa.BigInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("reserved >= 0 AND (actual IS NULL OR actual >= 0)"))
    op.create_index("ix_usage_period", "usage_entries", ["account_id", "metric", "created_at"])


def downgrade():
    op.drop_table("usage_entries")
    op.drop_table("account_policies")
