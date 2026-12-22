"""Give each linked Analytics connection its own copy of its authorized grant."""
from alembic import op
import sqlalchemy as sa

revision = "7daef9182c36"
down_revision = "31f9b3c8d74e"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("LOCK TABLE provider_connections IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        UPDATE provider_connections AS child
        SET credentials_encrypted = parent.credentials_encrypted
        FROM provider_connections AS parent
        WHERE child.google_grant_id = parent.id
          AND child.account_id = parent.account_id
          AND child.provider_key = 'google_analytics_4'
          AND parent.provider_key = 'google_search_console'
          AND child.credentials_encrypted IS NULL
    """)
    op.drop_column("provider_connections", "google_grant_id")


def downgrade():
    # Single-service tokens must stay independent, including after rollback.
    op.add_column("provider_connections", sa.Column("google_grant_id", sa.Uuid(),
                  sa.ForeignKey("provider_connections.id", ondelete="CASCADE"), unique=True))
