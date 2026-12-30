from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.account import INITIAL_ACCOUNT
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ProviderConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Account website login or historical record from before system settings."""
    __tablename__ = "provider_connections"
    account_id: Mapped[uuid.UUID] = mapped_column(index=True, default=INITIAL_ACCOUNT)
    # A connection is the provider plus what it was set up to do; two rows agreeing on both are one connection
    # added twice, which every collection task would then run (and pay for) twice. md5 because a custom endpoint's
    # config is larger than a btree entry allows.
    __table_args__ = (
        CheckConstraint("brand_id IS NULL", name="ck_provider_account_scope"),
        Index("uq_provider_connection_identity", "account_id", "provider_key", text("md5(config::text)"),
              unique=True, postgresql_where=text("brand_id IS NULL AND provider_key NOT IN ('google_analytics_4', 'google_search_console', 'bing_webmaster')")),
    )

    brand_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)
    provider_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)   # e.g. openai, gemini, gsc
    category: Mapped[str] = mapped_column(String(40), nullable=False)                   # ai, search_performance, ...
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # NULL preserves the connection's original model and automatic sampling behavior.
    chat_model_choice: Mapped[str | None] = mapped_column(String(120))
    analysis_model_choice: Mapped[str | None] = mapped_column(String(120))
    visibility_models: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    property_options: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True), deferred=True)
    credentials_encrypted: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)  # non-secret settings
    status: Mapped[str] = mapped_column(String(30), default="unverified", nullable=False)  # unverified|healthy|error|disabled
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    is_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class SystemProvider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One installation's non-secret collection settings and AI model choices."""
    __tablename__ = "system_providers"
    __table_args__ = (
        CheckConstraint("provider_key NOT IN ('google_search_console','google_analytics_4','bing_webmaster')",
                        name="ck_system_provider_key"),
        Index("uq_system_provider_config", "provider_key", text("md5(config::text)"), unique=True),
    )
    provider_key: Mapped[str] = mapped_column(String(60), nullable=False)   # e.g. openai, gemini, gsc
    category: Mapped[str] = mapped_column(String(40), nullable=False)                   # ai, search_performance, ...
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    chat_model_choice: Mapped[str | None] = mapped_column(String(120))
    analysis_model_choice: Mapped[str | None] = mapped_column(String(120))
    visibility_models: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)  # non-secret settings
    status: Mapped[str] = mapped_column(String(30), default="unverified", nullable=False)  # unverified|healthy|error|disabled
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class SystemModelCatalog(Base):
    __tablename__ = "system_model_catalogs"
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    models: Mapped[list[str]] = mapped_column(JSONB)


class ProviderUsage(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "provider_usage"

    brand_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)
    system_provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("system_providers.id", ondelete="SET NULL"))
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("provider_connections.id", ondelete="SET NULL"))
    provider_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(80), nullable=False)
    units: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    unit_type: Mapped[str] = mapped_column(String(30), default="requests", nullable=False)  # requests|tokens|urls
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("collection_jobs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class SystemCredential(Base):
    """A deployment credential saved from System settings, used while its environment variable is empty."""
    __tablename__ = "system_credentials"
    variable: Mapped[str] = mapped_column(String(60), primary_key=True)  # e.g. SERPAPI_API_KEY
    encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VendorCredentials(Base):
    __tablename__ = "vendor_credentials"
    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    vendor: Mapped[str] = mapped_column(String(60), primary_key=True)
    encrypted: Mapped[str] = mapped_column(Text, nullable=False)


class CredentialCheck(Base):
    __tablename__ = "credential_checks"
    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    provider_group: Mapped[str] = mapped_column(String(60), primary_key=True)
    entry: Mapped[str] = mapped_column(String(60), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    ok: Mapped[bool]
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ModelCatalog(Base):
    __tablename__ = "llm_model_catalogs"
    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    models: Mapped[list[str]] = mapped_column(JSONB)
