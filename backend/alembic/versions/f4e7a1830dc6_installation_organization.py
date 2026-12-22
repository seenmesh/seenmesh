"""Place existing accounts inside the installation's organization."""
import os

import sqlalchemy as sa
from alembic import op

revision = "f4e7a1830dc6"
down_revision = "b381d9ae5427"
branch_labels = None
depends_on = None


def upgrade():
    organizations = op.create_table(
        "organizations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_organization_singleton"),
    )
    op.bulk_insert(organizations, [{"id": 1, "name": os.getenv("ORGANIZATION_NAME") or "SeenMesh"}])
    op.add_column("users", sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"),
                                     nullable=False, server_default="1"))


def downgrade():
    op.drop_column("users", "organization_id")
    op.drop_table("organizations")
