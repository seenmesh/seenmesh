"""Add emailed invitations to a workspace."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d7c1a2f09b34"
down_revision = "c4b8019a63de"
branch_labels = depends_on = None


def upgrade():
    op.create_table("invitations",
        sa.Column("id", sa.UUID, primary_key=True),
        sa.Column("account_id", sa.UUID, nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("brand_roles", JSONB, nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("invited_by", sa.UUID),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "email", name="uq_invitation_email"))
    op.create_index("ix_invitations_account_id", "invitations", ["account_id"])


def downgrade():
    op.drop_table("invitations")
