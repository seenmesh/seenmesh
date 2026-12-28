"""Password hashing and session tokens.

PBKDF2-HMAC-SHA256 from the standard library: no extra dependency, and strong enough for a self-hosted tool when
the iteration count is kept current. Session tokens are random, stored only as a hash, and revocable.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 240_000
SALT_BYTES = 16
TOKEN_BYTES = 32


def _password_digest(password: str, salt: str, iterations: int, text_salt: bool) -> bytes:
    # Cloud logins use the literal salt field, while core stores random salt bytes as base64.
    salt_bytes = salt.encode() if text_salt else base64.b64decode(salt, validate=True)
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, iterations)


def hash_password(password: str, *, iterations: int = ITERATIONS, text_salt: bool = False) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    salt = secrets.token_hex(SALT_BYTES) if text_salt else base64.b64encode(secrets.token_bytes(SALT_BYTES)).decode()
    dk = _password_digest(password, salt, iterations, text_salt)
    return f"{ALGORITHM}${iterations}${salt}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str | None, *, text_salt: bool = False) -> bool:
    if not stored:
        return False
    try:
        algorithm, iterations, salt, hash_b64 = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        dk = _password_digest(password, salt, int(iterations), text_salt)
        expected = base64.b64decode(hash_b64, validate=True)
    except (ValueError, TypeError, OverflowError):
        return False
    return hmac.compare_digest(dk, expected)


def verify_login_password(password: str, stored: str | None, *, text_salt: bool = False,
                          dummy_iterations: int = ITERATIONS) -> bool:
    if not stored or stored.startswith("!"):
        # Spend the usual login cost for missing users and users with Google-only credentials.
        _password_digest(password, "bm8tcGFzc3dvcmQ=", dummy_iterations, text_salt)
        return False
    return verify_password(password, stored, text_salt=text_salt)


def needs_rehash(stored: str | None) -> bool:
    try:
        _, iterations, _, _ = (stored or "").split("$")
        return int(iterations) < ITERATIONS
    except ValueError:
        return True


def new_session_token(nbytes: int = TOKEN_BYTES) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pkce_challenge(verifier: str) -> str:
    hashed = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(hashed).rstrip(b"=").decode("ascii")
