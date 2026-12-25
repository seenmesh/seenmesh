"""Resolve provider connections into adapter instances; health checks; usage recording."""
from __future__ import annotations

import uuid
from collections import defaultdict
from itertools import count, zip_longest
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.base import ProviderAdapter
from app.adapters.registry import get_adapter_class
from app.services.credential_lists import credential_group
from app.core.config import get_settings
from app.core.secrets import decrypt_credentials, encrypt_credentials
from app.models import ProviderConnection, ProviderUsage
from app.models.provider import SystemProvider

Provider = ProviderConnection | SystemProvider


class ProviderNotConfigured(RuntimeError):
    """Raised when a job needs a provider that has not been configured. Never substituted with mock data."""


GOOGLE_PROVIDERS = ("google_search_console", "google_analytics_4")

WEBSITE_PROVIDERS = {*GOOGLE_PROVIDERS, "bing_webmaster"}

# Only these deployment variables may supply provider credentials.
# Never pass shared credentials to an account-selected destination.
ENV_CREDENTIALS: dict[str, dict[str, str]] = {
    "custom_source": {"api_key": "CUSTOM_SOURCE_API_KEY"},
    "pagespeed_insights": {"api_key": "GOOGLE_API_KEY"},
    "crux": {"api_key": "GOOGLE_API_KEY"},
    "gemini": {"api_key": "GEMINI_API_KEY"},
    "openai": {"api_key": "OPENAI_API_KEY"},
    "ahrefs_backlinks": {"api_token": "AHREFS_API_TOKEN"},
    "ahrefs_keywords": {"api_token": "AHREFS_API_TOKEN"},
    "semrush_backlinks": {"api_key": "SEMRUSH_API_KEY"},
    "semrush_keywords": {"api_key": "SEMRUSH_API_KEY"},
    "dataforseo_labs": {"login": "DATAFORSEO_LOGIN", "password": "DATAFORSEO_PASSWORD"},
    "dataforseo_backlinks": {"login": "DATAFORSEO_LOGIN", "password": "DATAFORSEO_PASSWORD"},
    "bluesky": {"handle": "BLUESKY_HANDLE", "app_password": "BLUESKY_APP_PASSWORD"},
    "instagram": {"user_id": "INSTAGRAM_USER_ID", "access_token": "INSTAGRAM_ACCESS_TOKEN"},
    "reddit": {"client_id": "REDDIT_CLIENT_ID", "client_secret": "REDDIT_CLIENT_SECRET"},
    "twitter": {"bearer_token": "X_BEARER_TOKEN"},
    "perplexity": {"api_key": "PERPLEXITY_API_KEY"},
    "claude": {"api_key": "ANTHROPIC_API_KEY"},
    "openrouter": {"api_key": "OPENROUTER_API_KEY"},
    "ollama": {"api_key": "OLLAMA_API_KEY"},
    "openai_compatible": {"api_key": "OPENAI_COMPATIBLE_API_KEY"},
    "bing_webmaster": {"api_key": "BING_API_KEY"},
    "serpapi_serp": {"api_key": "SERPAPI_API_KEY"},
    "serpapi_ai": {"api_key": "SERPAPI_API_KEY"},
    "serpapi_extract": {"api_key": "SERPAPI_API_KEY"},
    "serpapi_bing": {"api_key": "SERPAPI_API_KEY"},
    "serpapi_youtube": {"api_key": "SERPAPI_API_KEY"},
    "serpapi_tiktok": {"api_key": "SERPAPI_API_KEY"},
    "apify_semrush_backlinks": {"apify_token": "APIFY_API_TOKEN"},
    "apify_linkedin_posts": {"apify_token": "APIFY_API_TOKEN"},
}


def env_destination_matches(provider_key, config):
    if provider_key == "custom_source":
        from urllib.parse import urlsplit
        target = get_settings().custom_source_url.strip()
        config = config or {}
        # Only a fixed HTTPS endpoint can receive the operator's bearer token.
        # A second URL, custom headers or a POST template could redirect or echo it.
        try:
            parts = urlsplit(target)
        except ValueError:
            return False
        return (parts.scheme == "https" and bool(parts.hostname) and "{" not in parts.netloc and not parts.username
                and config.get("request_url") == target and "{api_key}" not in target
                and config.get("method", "GET") == "GET" and not config.get("headers_json")
                and not config.get("links_url"))
    if provider_key not in {"openai", "openai_compatible", "ollama", "perplexity", "bluesky"}:
        return True
    cls = get_adapter_class(provider_key)
    expected = {}
    if provider_key in {"openai_compatible", "ollama"}:
        endpoint = getattr(get_settings(), provider_key + "_base_url", "").strip()
        if endpoint:
            expected["base_url"] = endpoint
        elif provider_key == "openai_compatible":
            return False
    return credential_group(cls, config) == credential_group(cls, expected)


_turns = defaultdict(count)


def env_credential_vars(provider_key: str, account_id=None) -> dict[str, str]:
    settings = get_settings()
    # A Webmaster key grants access to the operator's verified sites. Cloud uses tenant OAuth.
    if provider_key == "bing_webmaster" and getattr(settings, "shared_cloud", False):
        return {}
    return {field: var for field, var in ENV_CREDENTIALS.get(provider_key, {}).items()
            if any(v.strip() for v in getattr(settings, var.lower(), "").split(","))}


def env_credential_slots(provider_key: str):
    """Number the original comma positions, including gaps and unmatched values."""
    fields = ENV_CREDENTIALS.get(provider_key, {})
    settings = get_settings()
    if provider_key == "bing_webmaster" and settings.shared_cloud:
        return
    columns = [[v.strip() for v in getattr(settings, var.lower(), "").split(",")] for var in fields.values()]
    for position, row in enumerate(zip_longest(*columns, fillvalue=""), start=1):
        if any(row):
            yield position, dict(zip(fields, row))


def env_credentials(provider_key: str, account_id=None, *, rotate=True) -> dict[str, str]:
    fields = ENV_CREDENTIALS.get(provider_key, {})
    rows = list(dict.fromkeys(tuple(row.values()) for _, row in env_credential_slots(provider_key)
                              if all(row.values())))
    if not rows:
        return {}
    index = next(_turns[tuple(fields.values())]) % len(rows) if rotate and len(rows) > 1 else 0
    return dict(zip(fields, rows[index]))


def google_client_credentials() -> dict[str, str]:
    """The deployment owns the OAuth application. Each account owns its grant."""
    s = get_settings()
    return {"client_id": s.google_oauth_client_id,
            "client_secret": s.google_oauth_client_secret}


# Reserved legacy settings key. New connections always use the account configuration.
OVERRIDES_KEY = "provider_overrides"
# Legacy brand settings key. The account analyst now applies to every brand.
ANALYST_KEY = "analyst_connection_id"


def is_preferred_analyst(conn) -> bool:
    choice = getattr(conn, "analysis_model_choice", None)
    return bool(choice) if choice is not None else bool((conn.config or {}).get("use_for_analysis"))


def connection_credentials(conn: Provider) -> dict:
    if conn.provider_key in GOOGLE_PROVIDERS or (
            conn.provider_key == "bing_webmaster" and (conn.config or {}).get("auth_mode") == "oauth"):
        return decrypt_credentials(conn.credentials_encrypted)
    return {}


def deployment_config(key: str, config: dict) -> dict:
    """Endpoint addresses follow the current deployment, never saved input."""
    if key in {"ollama", "openai_compatible"}:
        endpoint = getattr(get_settings(), key + "_base_url").strip().rstrip("/")
        if endpoint:
            return {**config, "base_url": endpoint}
    if key == "custom_source":
        return {**config, "request_url": get_settings().custom_source_url.strip()}
    return config


def build_adapter(conn: Provider) -> ProviderAdapter:
    cls = get_adapter_class(conn.provider_key)
    creds = connection_credentials(conn)
    if conn.provider_key in GOOGLE_PROVIDERS:
        creds = {**creds, **google_client_credentials()}
    config = conn.config or {}
    if isinstance(conn, SystemProvider):
        config = deployment_config(conn.provider_key, config)
    creds = resolved_credentials(None, cls, getattr(conn, "account_id", None), config, creds)
    if cls.category == "ai" and getattr(get_settings(), "shared_cloud", False) and not creds.get("api_key"):
        raise ProviderNotConfigured(f"{cls.display_name} is unavailable. Contact your administrator.")
    if getattr(conn, "analysis_model_choice", None):
        config = {**config, "analysis_model": conn.analysis_model_choice}
    adapter = cls(credentials=creds, config=config)
    if conn.provider_key == "bing_webmaster" and config.get("auth_mode") == "oauth":
        from functools import partial
        from app.services.bing_oauth import access_token
        adapter.oauth_token = partial(access_token, conn.id, conn.account_id)
    return adapter


def resolved_credentials(db, cls, account_id, config=None, stored=None, *, rotate=True):
    if cls.key in GOOGLE_PROVIDERS:
        return stored or {}
    if cls.key == "bing_webmaster" and (config or {}).get("auth_mode") == "oauth":
        return {}
    if not env_destination_matches(cls.key, config):
        return {}
    return env_credentials(cls.key, account_id, rotate=rotate)


def build_connectionless_adapter(provider_key: str, config: dict[str, Any] | None = None, *, account_id=None, db=None) -> ProviderAdapter:
    cls = get_adapter_class(provider_key)
    return cls(credentials=resolved_credentials(db, cls, account_id, config), config=config or {})


def connection_features(conn: Provider) -> set[str]:
    """What this particular connection can do.

    Read from the connection's own config rather than from the class, because a provider that is a blank slate is
    whatever it was pointed at: one custom JSON endpoint returns mentions, another returns referring domains, and
    only the saved config says which. `get_capabilities()` already takes `self.config` into account, so this just
    stops throwing that config away. Credentials are not needed and not decrypted.

    `ProviderAdapter.declared_features()` remains the class-level answer — everything the provider could do — and
    is what the Integrations page lists and what error messages suggest.
    """
    try:
        cls = get_adapter_class(conn.provider_key)
    except KeyError:
        return set()
    try:
        return set(cls(config=conn.config or {}).get_capabilities().features)
    except Exception:  # noqa: BLE001 — a provider that cannot describe itself must not break job selection
        return set(cls.declared_features())


def find_connection(db: Session, brand_id: uuid.UUID | None, provider_key: str, enabled_only: bool = True) -> Provider | None:
    model = ProviderConnection if provider_key in WEBSITE_PROVIDERS else SystemProvider
    stmt = select(model).where(model.provider_key == provider_key)
    if enabled_only:
        stmt = stmt.where(model.is_enabled.is_(True))
    return db.scalar(stmt.order_by(model.created_at, model.id).limit(1))


def get_adapter(db: Session, brand_id: uuid.UUID | None, provider_key: str) -> tuple[ProviderAdapter, Provider | None]:
    conn = find_connection(db, brand_id, provider_key)
    if conn is not None:
        return build_adapter(conn), conn
    cls = get_adapter_class(provider_key)
    if not cls.requires_connection:
        return build_connectionless_adapter(provider_key, account_id=db.info.get("account_id"), db=db), None
    raise ProviderNotConfigured(f"Provider '{cls.display_name}' is not configured. Check System settings → Data providers.")


def website_adapter(db: Session, provider_key: str, connection_id: uuid.UUID | None):
    if connection_id is None:
        return get_adapter(db, None, provider_key)
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key != provider_key or not conn.is_enabled:
        raise ProviderNotConfigured("Choose an enabled connection in brand settings.")
    return build_adapter(conn), conn


def list_connections_for(db: Session, brand_id: uuid.UUID | None, category: str) -> list[Provider]:
    rows = list(db.scalars(select(SystemProvider).where(
        SystemProvider.category == category, SystemProvider.is_enabled.is_(True)
    ).order_by(SystemProvider.created_at, SystemProvider.id)).all())
    if category in {"search_performance", "analytics"}:
        rows.extend(db.scalars(select(ProviderConnection).where(
            ProviderConnection.provider_key.in_(WEBSITE_PROVIDERS), ProviderConnection.category == category,
            ProviderConnection.is_enabled.is_(True)).order_by(ProviderConnection.created_at, ProviderConnection.id)).all())
    return rows


def upsert_credentials(conn: ProviderConnection, new_values: dict[str, Any]) -> bool:
    """Merge new credential values with stored ones; empty strings leave existing values untouched."""
    current = decrypt_credentials(conn.credentials_encrypted)
    merged = {**current, **{k: v for k, v in new_values.items() if v is not None and v != ""}}
    if merged == current:
        return False
    if conn.provider_key in (*GOOGLE_PROVIDERS, "bing_webmaster"):
        conn.property_options = None
    conn.credentials_encrypted = encrypt_credentials(merged)
    return True


def credential_preview(conn: ProviderConnection) -> dict[str, str]:
    """Only website grants need a presence indicator for reconnecting."""
    if conn.provider_key in GOOGLE_PROVIDERS:
        return {"refresh_token": "present"} if connection_credentials(conn).get("refresh_token") else {}
    return {}


def run_health_check(db: Session, conn: ProviderConnection) -> dict[str, Any]:
    try:
        adapter = build_adapter(conn)
        res = adapter.health_check()
        if res.ok and conn.provider_key == "bing_webmaster":
            conn.property_options = res.details["property_options"]
        conn.status = "healthy" if res.ok else "error"
        conn.last_error = None if res.ok else res.message[:2000]
        payload = {"ok": res.ok, "message": res.message, "details": res.details}
    except Exception as exc:  # noqa: BLE001
        conn.status = "error"
        conn.last_error = str(exc)[:2000]
        payload = {"ok": False, "message": str(exc), "details": {}}
    conn.last_checked_at = datetime.now(UTC)
    db.commit()
    return payload


def record_usage(db: Session, *, brand_id: uuid.UUID | None, provider_key: str, operation: str,
                 connection_id: uuid.UUID | None = None, job_id: uuid.UUID | None = None, units: float = 1,
                 unit_type: str = "requests", tokens_in: int = 0, tokens_out: int = 0, details: dict[str, Any] | None = None) -> None:
    website = provider_key in WEBSITE_PROVIDERS
    db.add(ProviderUsage(brand_id=brand_id, connection_id=connection_id if website else None,
                         system_provider_id=None if website else connection_id, provider_key=provider_key, operation=operation,
                         units=units, unit_type=unit_type, tokens_in=tokens_in, tokens_out=tokens_out, job_id=job_id,
                         details=details or {}))


def usage_tokens(usage: dict[str, Any]) -> tuple[int, int]:
    """Normalize token counts across OpenAI (prompt_tokens/input_tokens) and Gemini (promptTokenCount)."""
    tin = usage.get("prompt_tokens") or usage.get("input_tokens") or usage.get("promptTokenCount") or 0
    tout = usage.get("completion_tokens") or usage.get("output_tokens") or usage.get("candidatesTokenCount") or 0
    return int(tin), int(tout)
