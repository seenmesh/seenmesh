"""Remove crawler findings that the home page check already disproved.

SiteOne does not ask for Brotli, WebP or AVIF, so it reports them missing on sites that serve them. The crawl now
drops those findings when its own check confirms support. This does the same for crawls already stored.
"""
from alembic import op

revision = "c5e19a72b804"
down_revision = "b2d8f03a6e41"
branch_labels = depends_on = None

DROP_DISPROVED = """
WITH gone AS (
    DELETE FROM audit_findings f USING page_snapshots p
    WHERE p.crawl_run_id = f.crawl_run_id AND p.path = '/'
      AND ((f.code = 'site_brotli_support' AND p.signals->>'serves_brotli' = 'true')
        OR (f.code = 'site_webp_support' AND p.signals->>'serves_webp' = 'true')
        OR (f.code = 'site_avif_support' AND p.signals->>'serves_avif' = 'true'))
    RETURNING f.crawl_run_id, f.severity
), totals AS (
    SELECT crawl_run_id, severity, count(*) AS n FROM gone GROUP BY crawl_run_id, severity
)
UPDATE crawl_runs r
SET findings_count = (
    SELECT jsonb_object_agg(c.key, GREATEST(0, c.value::int - COALESCE(
        (SELECT t.n FROM totals t WHERE t.crawl_run_id = r.id AND t.severity = c.key), 0)))
    FROM jsonb_each_text(r.findings_count::jsonb) AS c)
WHERE r.id IN (SELECT crawl_run_id FROM totals) AND r.findings_count IS NOT NULL
"""


def upgrade():
    op.execute(DROP_DISPROVED)


def downgrade():
    # The next crawl reports whatever is still true.
    pass
