from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel


class LoginChallenge(BaseModel):
    turnstile_token: str = Field(default="", repr=False, exclude=True)


class LoginIn(LoginChallenge):
    email: EmailStr
    password: str


class SignupIn(LoginIn):
    full_name: str = Field(min_length=1, max_length=150)
    password_confirmation: str


class UserOut(ORMModel):
    is_account_owner: bool = False
    email_verification_pending: bool = False
    google_link_required: bool = False
    id: uuid.UUID
    email: str
    name: str | None
    role: str
    is_active: bool
    last_login_at: datetime | None
    must_change_password: bool
    created_at: datetime


class ProfileOut(UserOut):
    timezone: str | None = None


class SessionOut(BaseModel):
    token: str
    expires_at: datetime
    user: ProfileOut


class BrandAssignment(BaseModel):
    brand_id: uuid.UUID
    role: str = "viewer"


class UserCreate(BaseModel):
    email: EmailStr
    password: str | None = Field(default=None, min_length=8, max_length=200)
    name: str | None = None
    role: str = "member"
    must_change_password: bool = False
    brand_ids: list[uuid.UUID] = Field(default_factory=list)
    brand_role: str = "editor"
    brand_assignments: list[BrandAssignment] = Field(default_factory=list)


class InvitationIn(BaseModel):
    email: EmailStr
    role: str = "member"
    brand_assignments: list[BrandAssignment] = Field(default_factory=list)


class InvitationOut(ORMModel):
    id: uuid.UUID
    email: str
    role: str
    brand_roles: dict[str, str]
    created_at: datetime
    expires_at: datetime
    # Present only in the response that creates the link. The link is never stored.
    link: str | None = None
    email_sent: bool = False


class InvitationPreview(BaseModel):
    email: str
    workspace: str
    registered: bool


class InvitationAccept(BaseModel):
    full_name: str = Field(default="", max_length=150)
    password: str = Field(default="", max_length=256)
    password_confirmation: str = Field(default="", max_length=256)


class UserUpdate(BaseModel):
    email: EmailStr | None = None
    name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)
    must_change_password: bool | None = None


class AccountSettings(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    display_name: str = Field(min_length=1, max_length=200)


def profile_timezone(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) > 64 or value.startswith(("posix/", "right/")) or value in ("localtime", "posixrules"):
        raise ValueError("Choose a valid time zone.")
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Choose a valid time zone.") from exc
    return value


class ProfileUpdate(BaseModel):
    """What a signed-in person may change about their own account. Role and status are deliberately absent."""
    name: str | None = Field(default=None, max_length=200)
    timezone: str | None = None

    _validate_timezone = field_validator("timezone")(profile_timezone)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


class MemberIn(BaseModel):
    user_id: uuid.UUID
    role: str = "editor"


class RoleIn(BaseModel):
    """Role on one brand: owner | editor | viewer."""
    role: str


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    name: str | None
    role: str          # stored per-brand role (owner | editor | viewer)
    user_role: str     # stored account role (admin | member)
    effective_role: str  # the single role the UI shows
    is_active: bool
    added_at: datetime
