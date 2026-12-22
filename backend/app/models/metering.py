"""Account usage survives removal of the brand, provider or job that incurred it."""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class AccountPolicy(Base):
    __tablename__ = "account_policies"
    __table_args__ = (CheckConstraint("ends_at > starts_at"),)

    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enabled: Mapped[bool]
    limits: Mapped[dict[str, Any]]


class UsageEntry(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "usage_entries"
    __table_args__ = (
        Index("ix_usage_period", "account_id", "metric", "created_at"),
        CheckConstraint("reserved >= 0 AND (actual IS NULL OR actual >= 0)"),
    )

    account_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID | None]
    job_id: Mapped[uuid.UUID | None]
    metric: Mapped[str] = mapped_column(String(40))
    operation: Mapped[str | None] = mapped_column(String(100))
    reserved: Mapped[int] = mapped_column(BigInteger)
    actual: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
