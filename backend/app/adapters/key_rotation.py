"""Retry a rejected HTTP request once per alternative deployment key.

Only providers with interchangeable keys use this auth flow. Never retry a
transport failure, a successful stream, or a request under another identity.
"""
from contextlib import contextmanager
from contextvars import ContextVar

import httpx

from app.core.config import get_settings


_single_key = ContextVar("single_key", default=False)


@contextmanager
def single_key_check():
    """A diagnostic must reflect the selected credential, even on HTTP 429."""
    token = _single_key.set(True)
    try:
        yield
    finally:
        _single_key.reset(token)


class KeyRotation(httpx.Auth):
    def __init__(self, alternatives):
        self.alternatives = alternatives

    def auth_flow(self, request):
        response = yield request
        for key in self.alternatives:
            if response.status_code != 429:
                return
            if request.headers.get("authorization", "").startswith("Bearer "):
                request.headers["authorization"] = f"Bearer {key}"
            elif "x-api-key" in request.headers:
                request.headers["x-api-key"] = key
            elif "x-goog-api-key" in request.headers:
                request.headers["x-goog-api-key"] = key
            else:
                param = next((p for p in ("api_key", "key") if p in request.url.params), None)
                if not param:
                    return
                request.url = request.url.copy_set_param(param, key)
            response = yield request


def key_rotation(variable, selected):
    """Opt in only when the adapter received a key for this exact destination."""
    if not selected or _single_key.get():
        return {}
    keys = list(dict.fromkeys(k.strip() for k in getattr(get_settings(), variable, "").split(",") if k.strip()))
    if len(keys) < 2 or selected not in keys:
        return {}
    index = keys.index(selected)
    return {"auth": KeyRotation(keys[index + 1:] + keys[:index])}
