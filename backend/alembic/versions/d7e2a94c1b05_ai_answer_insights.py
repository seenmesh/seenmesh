"""Store the searches an assistant ran and how an answer describes each company."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d7e2a94c1b05"
down_revision = "d7c1a2f09b34"
branch_labels = depends_on = None


def upgrade():
    # NULL means "not read from the provider response yet", which is different from an answer that ran no search.
    op.add_column("ai_answer_observations", sa.Column("search_queries", JSONB))
    op.add_column("ai_answer_mentions", sa.Column("perception", JSONB))


def downgrade():
    op.drop_column("ai_answer_mentions", "perception")
    op.drop_column("ai_answer_observations", "search_queries")
