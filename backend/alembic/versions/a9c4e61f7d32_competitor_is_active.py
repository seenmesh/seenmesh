"""Let a competitor be disabled without removing it.

A disabled competitor keeps its row and history, so discovery does not suggest it again, but new runs and reports
leave it out.
"""
import sqlalchemy as sa
from alembic import op

revision = "a9c4e61f7d32"
down_revision = "e3b7c5d1a208"
branch_labels = depends_on = None


def upgrade():
    op.add_column("competitors", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    op.drop_column("competitors", "is_active")
