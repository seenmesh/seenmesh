"""Show YouTube mentions under the platform name instead of the channel name.

The channel stays in the author column, as for every other mention source.
"""
from alembic import op

revision = "e3b7c5d1a208"
down_revision = "d7e2a94c1b05"
branch_labels = depends_on = None


def upgrade():
    op.execute("""UPDATE brand_mentions SET source_name = 'YouTube'
                  WHERE provider_key = 'serpapi_youtube' AND source_name IS DISTINCT FROM 'YouTube'""")


def downgrade():
    # The channel name is still in the author column.
    op.execute("""UPDATE brand_mentions SET source_name = author
                  WHERE provider_key = 'serpapi_youtube' AND author IS NOT NULL""")
