from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SubmissionTarget(UUIDPrimaryKeyMixin, Base):
    """A place to submit or claim a listing: directory, citation site, marketplace, subreddit, newsletter, etc.

    Mirrored monthly from the public awesome-submitlist dataset and keyed by the source `slug`. An optional
    embedding of its text (name + audience + description + categories) powers semantic matching.
    """
    __tablename__ = "submission_targets"

    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    website_url: Mapped[str | None] = mapped_column(String(1000))
    submission_url: Mapped[str | None] = mapped_column(String(1000))
    logo_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[str | None] = mapped_column(Text)
    eligibility: Mapped[str | None] = mapped_column(Text)
    pricing: Mapped[str | None] = mapped_column(String(40))
    pricing_note: Mapped[str | None] = mapped_column(Text)
    link_type: Mapped[str | None] = mapped_column(String(40))
    domain_rating: Mapped[int | None] = mapped_column(Integer)
    monthly_traffic: Mapped[int | None] = mapped_column(Integer)
    categories: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    subreddit: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(Float))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    catalog: Mapped[str] = mapped_column(String(32), server_default="awesome-submitlist", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    route: Mapped[str | None] = mapped_column(String(24))


class Placement(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Brand-owned decisions survive retirement of a catalog entry or regeneration of a task."""
    __tablename__ = "brand_placements"
    __table_args__ = (UniqueConstraint("brand_id", "key", name="uq_brand_placement_key"),)

    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    site_url: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(24))
    claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    monitor: Mapped[bool] = mapped_column(Boolean, default=False)
    public_url: Mapped[str | None] = mapped_column(String(2000))
    submitted_on: Mapped[date | None] = mapped_column(Date)
    published_on: Mapped[date | None] = mapped_column(Date)
    cost: Mapped[str] = mapped_column(String(80), default="")
    requirements: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
