"""Each SeenMesh database belongs to one organization."""
from sqlalchemy import CheckConstraint, Integer, String, event
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (CheckConstraint("id = 1", name="ck_organization_singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(200))


@event.listens_for(Organization.__table__, "after_create")
def seed_organization(table, connection, **kwargs):
    connection.execute(table.insert().values(id=1, name="SeenMesh"))
