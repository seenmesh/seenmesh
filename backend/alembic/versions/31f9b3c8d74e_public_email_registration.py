"""Track unverified public signups and authenticated Google links."""
import sqlalchemy as sa
from alembic import op

revision = "31f9b3c8d74e"
down_revision = "f4e7a1830dc6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("email_verification_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("google_login_states", sa.Column("link_session_hash", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("google_login_states", "link_session_hash")
    op.drop_column("users", "email_verification_pending")
