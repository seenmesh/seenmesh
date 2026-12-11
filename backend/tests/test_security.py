import pytest

from app.core import security
from app.core.security import hash_password, hash_token, needs_rehash, new_session_token, verify_login_password, verify_password


def test_password_roundtrip_and_uniqueness():
    h1, h2 = hash_password("correct horse battery"), hash_password("correct horse battery")
    assert h1 != h2  # salted
    assert verify_password("correct horse battery", h1)
    assert not verify_password("Correct horse battery", h1)
    assert not verify_password("", h1)


@pytest.mark.parametrize(("text_salt", "encoded_digest"), [
    (False, "deXpIjzlT3tpDs9Sv1JwPvVW3TUswjM5vdI0fx/QGEU="),
    (True, "aqshhbH6f68/IkMU0lKa1M/bkL5hNBEfeKwrhGZ46yA="),
])
def test_existing_password_formats(text_salt, encoded_digest):
    # The same salt field is valid in both formats. Its meaning comes from the credential store.
    stored = f"pbkdf2_sha256$1000$a1b2c3d4${encoded_digest}"
    assert verify_password("correct horse battery", stored, text_salt=text_salt)
    assert not verify_password("correct horse battery", stored, text_salt=not text_salt)
    assert verify_login_password("correct horse battery", stored, text_salt=text_salt)
    assert not verify_login_password("other password", stored, text_salt=text_salt)


@pytest.mark.parametrize("stored", [None, "", "!google-only"])
def test_missing_password_pays_configured_login_cost(monkeypatch, stored):
    calls = []

    def derive(algorithm, password, salt, iterations):
        calls.append(iterations)
        return bytes(32)

    monkeypatch.setattr(security.hashlib, "pbkdf2_hmac", derive)
    assert not verify_login_password("test", stored)
    assert not verify_login_password("test", stored, text_salt=True, dummy_iterations=1_000_000)
    assert calls == [security.ITERATIONS, 1_000_000]


def test_verify_handles_missing_or_corrupt_hash():
    assert not verify_password("anything", None)
    assert not verify_password("anything", "")
    assert not verify_password("anything", "garbage")
    assert not verify_password("anything", "md5$1$a$b")


def test_short_password_rejected():
    with pytest.raises(ValueError):
        hash_password("short")


def test_needs_rehash_detects_weak_iterations():
    assert needs_rehash("pbkdf2_sha256$1000$c2FsdA==$aGFzaA==")
    assert not needs_rehash(hash_password("a-long-enough-password"))
    assert needs_rehash(None)


def test_session_tokens_are_random_and_hashed():
    a, b = new_session_token(), new_session_token()
    assert a != b and len(a) > 30
    assert hash_token(a) == hash_token(a) and hash_token(a) != hash_token(b)
    assert a not in hash_token(a)  # the raw token is never recoverable from storage
