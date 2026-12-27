"""Cloudflare Turnstile verification for browser forms."""

from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from app.core.config import get_settings

AUTH_ACTION = "cloud_auth"
VERIFY_ACTION = "cloud_verify"
SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
UNAVAILABLE = "Security verification is unavailable. Please try again later."
REJECTED = "Complete the security check and try again."


def public_config(action: str = AUTH_ACTION) -> dict[str, str] | None:
    settings = get_settings()
    site = settings.turnstile_site_key.strip()
    secret = settings.turnstile_secret_key.strip()
    if not settings.turnstile_site_key and not settings.turnstile_secret_key:
        return None
    if not site or not secret or site == secret:
        raise HTTPException(503, UNAVAILABLE)
    return {"siteKey": site, "action": action}


def verify(token: str, action: str = AUTH_ACTION, *, expected_origin: str | None = None) -> None:
    if public_config(action) is None:
        return
    if not token or len(token) > 2048 or not token.isascii() or token.isspace():
        raise HTTPException(403, REJECTED)
    settings = get_settings()
    try:
        hostname = urlsplit(expected_origin or settings.public_base_url).hostname
        if not hostname:
            raise HTTPException(503, UNAVAILABLE)
        response = httpx.post(
            SITEVERIFY,
            data={"secret": settings.turnstile_secret_key.strip(), "response": token},
            timeout=5.0,
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, UNAVAILABLE) from None
    if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
        raise HTTPException(503, UNAVAILABLE)
    errors = result.get("error-codes")
    if isinstance(errors, list) and any(code in errors for code in (
        "internal-error", "invalid-input-secret", "missing-input-secret"
    )):
        raise HTTPException(503, UNAVAILABLE)
    if (
        result.get("success") is not True
        or result.get("hostname") != hostname
        or result.get("action") != action
    ):
        raise HTTPException(403, REJECTED)
