"""Remove a competitor's own website from its aliases.

Discovery used to store the site as an alias as well as a website, so the edit form showed hostnames where other
spellings of the name belong. An alias is kept when the host is not one of the competitor's websites.
"""
from alembic import op

revision = "b2d8f03a6e41"
down_revision = "a9c4e61f7d32"
branch_labels = depends_on = None

OWN_HOST = """EXISTS (SELECT 1 FROM domains d WHERE d.competitor_id = c.id
                      AND lower(regexp_replace(d.hostname, '^www\\.', '')) = lower(regexp_replace(a.alias, '^www\\.', '')))"""


CLEANUP = f"""UPDATE competitors c
              SET aliases = ARRAY(SELECT a.alias FROM unnest(c.aliases) WITH ORDINALITY AS a(alias, n)
                                  WHERE NOT {OWN_HOST} ORDER BY a.n)
              WHERE EXISTS (SELECT 1 FROM unnest(c.aliases) AS a(alias) WHERE {OWN_HOST})"""


def upgrade():
    op.execute(CLEANUP)


def downgrade():
    # The websites are still listed under the competitor.
    pass
