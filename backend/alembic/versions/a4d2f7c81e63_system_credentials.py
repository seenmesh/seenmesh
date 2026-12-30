"""Deployment credentials saved from System settings, used while the environment variable is empty."""
from alembic import op

revision = "a4d2f7c81e63"
down_revision = "c5e19a72b804"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE system_credentials (
            variable varchar(60) PRIMARY KEY, encrypted text NOT NULL, updated_at timestamptz NOT NULL
        )
    """)


def downgrade():
    op.drop_table("system_credentials")
