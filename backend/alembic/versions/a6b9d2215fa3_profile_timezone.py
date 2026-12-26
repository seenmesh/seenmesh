"""Optional display time zone for self-hosted users."""
import sqlalchemy as sa
from alembic import op

revision = "a6b9d2215fa3"
down_revision = "142e808caf45"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("timezone", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("users", "timezone")
