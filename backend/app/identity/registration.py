"""Password signup shared by the account directory and standalone installations."""

from typing import Callable, TypeVar

from fastapi import HTTPException
from pydantic import EmailStr

from app.core.config import get_settings

from .security import hash_password
from .security import full_name

T = TypeVar("T")


def register_password_account(
    *,
    email: EmailStr,
    password: str,
    confirmation: str,
    create_account: Callable[[str, str, str], T],
    name: str,
    directory: bool = False,
) -> T:
    """Validate the registration and ask the store to create the login and default account atomically."""
    if not get_settings().public_signup_enabled:
        raise HTTPException(403, "Public signup is disabled")
    email = str(email).lower()
    if len(email) > 254 or password != confirmation:
        raise HTTPException(422, "Check the email and repeated password")
    name = full_name(name)
    encoded = hash_password(password, email, text_salt=directory)
    return create_account(name, email, encoded)
