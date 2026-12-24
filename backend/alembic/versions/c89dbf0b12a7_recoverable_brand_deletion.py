"""Keep deleted brands recoverable for seven days."""
import sqlalchemy as sa
from alembic import op

revision = "c89dbf0b12a7"
down_revision = "835a912cf7d1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("brands", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("brands", sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("brands", "restored_at")
    op.drop_column("brands", "deleted_at")
