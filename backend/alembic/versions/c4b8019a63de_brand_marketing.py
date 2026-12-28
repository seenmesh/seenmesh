"""Add reviewed brand context, catalog provenance and brand-owned placements."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c4b8019a63de"
down_revision = "a6b9d2215fa3"
branch_labels = depends_on = None


def upgrade():
    for key in ("marketing_profile", "launch_plan"):
        op.add_column("brands", sa.Column(key, JSONB, nullable=False, server_default="{}"))
    op.add_column("submission_targets", sa.Column("catalog", sa.String(32), nullable=False, server_default="awesome-submitlist"))
    op.add_column("submission_targets", sa.Column("active", sa.Boolean, nullable=False, server_default="true"))
    op.add_column("submission_targets", sa.Column("route", sa.String(24)))
    op.create_table("brand_placements",
        sa.Column("id", sa.UUID, primary_key=True),
        sa.Column("brand_id", sa.UUID, sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("site_url", sa.String(2000), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("claimed", sa.Boolean, nullable=False),
        sa.Column("monitor", sa.Boolean, nullable=False),
        sa.Column("public_url", sa.String(2000)),
        sa.Column("submitted_on", sa.Date),
        sa.Column("published_on", sa.Date),
        sa.Column("cost", sa.String(80), nullable=False),
        sa.Column("requirements", sa.Text, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "key", name="uq_brand_placement_key"))
    op.create_index("ix_brand_placements_brand_id", "brand_placements", ["brand_id"])
    # Historical inferences came from domain mentions. Keep the task and its activity intact.
    op.execute("""UPDATE plan_items SET suggestions = suggestions - 'already_present'
        WHERE key='business:listings' AND suggestions ? 'already_present'""")


def downgrade():
    op.drop_table("brand_placements")
    for key in ("route", "active", "catalog"):
        op.drop_column("submission_targets", key)
    for key in ("marketing_profile", "launch_plan"):
        op.drop_column("brands", key)
