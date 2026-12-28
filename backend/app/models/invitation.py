"""An emailed offer to join a workspace. The row is removed when it is accepted or revoked."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class Invitation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "invitations"
    __table_args__ = (UniqueConstraint("account_id", "email", name="uq_invitation_email"),)

    account_id: Mapped[uuid.UUID] = mapped_column(index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)  # admin | member
    # Brand ID to brand role, applied when the person accepts.
    brand_roles: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, nullable=False)
    # Only the hash is stored, so a database reader cannot accept on someone's behalf.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
