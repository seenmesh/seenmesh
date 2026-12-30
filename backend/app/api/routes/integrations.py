from __future__ import annotations

import json
import math
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy.orm import Session, undefer

from app.adapters.base import ProviderError
from app.adapters.registry import ADAPTERS, CATEGORIES, PLANNED_ADAPTERS, get_adapter_class
from app.adapters.google_auth import build_auth_url, exchange_code, fetch_userinfo
from app.api.deps import get_principal, require_admin, require_system_admin
from app.api.routes.llm_settings import PROVIDERS as LLM_PROVIDERS, router as llm_settings_router
from app.core.config import get_settings
from app.core.db import get_db
from app.api.system_db import system_db
from app.models.provider import SystemProvider
from app.services.policy import reserve
from app.core.secrets import decrypt_credentials, encrypt_credentials
from app.services import bing_oauth, provider_checks, system_credentials
from app.models.account import INITIAL_ACCOUNT
from app.models import ProviderUsage, CrawlRun, Domain, OAuthState, Brand, ProviderConnection
from app.schemas.integrations import ConnectionIn, ConnectionOut, ConnectionUpdate
from app.services.providers import (GOOGLE_PROVIDERS, WEBSITE_PROVIDERS, connection_credentials, build_adapter, build_connectionless_adapter, credential_preview,
                                     ENV_CREDENTIALS, deployment_endpoint, is_preferred_analyst, env_credential_vars, google_client_credentials,
                                     run_health_check, upsert_credentials, resolved_credentials)

router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(require_admin)])
system_router = APIRouter()
system_router.include_router(llm_settings_router)
status_router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(get_principal), Depends(require_system_admin)])
# Google redirects the user's browser here, so this endpoint cannot require a session. It is protected instead by the
# one-time `state` token: random, stored hashed-by-value in the database, single use and valid for 15 minutes.
public_router = APIRouter(prefix="/integrations", tags=["integrations"])
NAMED_WEBSITE_CONNECTIONS = WEBSITE_PROVIDERS
OAUTH_STATE_TTL = timedelta(minutes=15)


def _google_identifier(credentials: dict, oauth: bool) -> str | None:
    if oauth:
        return credentials.get("google_subject")
    info = credentials.get("service_account_json") or {}
    if isinstance(info, str):
        try:
            info = json.loads(info)
        except ValueError:
            return None
    if isinstance(info, dict):
        return info.get("client_id") or info.get("client_email")
    return None


def _lock_grants(db, account, provider):
    if provider in GOOGLE_PROVIDERS:
        provider = "google_website"
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(str(account)), func.hashtext(provider))))


def _matching_grant(db, provider, credentials, oauth):
    account = db.info.get("account_id") or INITIAL_ACCOUNT
    def identifier(values):
        if provider == "bing_webmaster":
            return bing_oauth.webmaster_id(values) if oauth else values.get("api_key")
        return _google_identifier(values, oauth)

    target = identifier(credentials)
    if not target:
        return None
    # Serialize lookup and insert even when there are no existing rows to lock.
    _lock_grants(db, account, provider)
    rows = db.scalars(select(ProviderConnection).where(ProviderConnection.account_id == account,
                      ProviderConnection.provider_key == provider)).all()
    for row in rows:
        if (row.config.get("auth_mode") == "oauth") == oauth and identifier(connection_credentials(row)) == target:
            return row
    return None


def _save_google_login(db, key, values, oauth, selected=None):
    """Save just the authorized service, retaining existing website bindings."""
    account = db.info.get("account_id") or INITIAL_ACCOUNT
    row = _matching_grant(db, key, values, oauth)
    if selected is not None and row is not None and row.id != selected.id:
        field = Domain.gsc_connection_id if key == "google_search_console" else Domain.ga4_connection_id
        db.execute(update(Domain).where(field == selected.id).values({field: row.id}))
        db.execute(update(ProviderUsage).where(ProviderUsage.connection_id == selected.id).values(connection_id=row.id))
        db.delete(selected)
    elif selected is not None:
        row = selected
    if row is None:
        cls = get_adapter_class(key)
        row = ProviderConnection(account_id=account, provider_key=key, category=cls.category,
                                 display_name=cls.display_name, config={})
        db.add(row)
    row.config = {**row.config, "auth_mode": "oauth" if oauth else "service_account"}
    if decrypt_credentials(row.credentials_encrypted) != values:
        row.credentials_encrypted = encrypt_credentials(values)
        row.status = "unverified"
        row.property_options = None
    return row


def _out(conn: ProviderConnection) -> ConnectionOut:
    o = ConnectionOut.model_validate(conn)
    if conn.provider_key in GOOGLE_PROVIDERS:
        o.provider_account_id = _google_identifier(connection_credentials(conn), conn.config.get("auth_mode") == "oauth")
    elif conn.provider_key == "bing_webmaster" and conn.config.get("auth_mode") == "oauth":
        o.provider_account_id = bing_oauth.webmaster_id(decrypt_credentials(conn.credentials_encrypted))
    if conn.provider_key == "rss":
        o.config = {k: v for k, v in o.config.items() if k != "feeds"}
    o.credential_preview = credential_preview(conn)
    return o


def _check_scope(brand_id: uuid.UUID | None) -> None:
    if brand_id is not None:
        raise HTTPException(400, "Connect website data sources under Integrations.")


@system_router.get("/providers")
def list_providers(db: Session = Depends(system_db)):
    catalog = list(ADAPTERS.values())
    if get_settings().ollama_base_url or db.scalar(select(SystemProvider.id).where(
            SystemProvider.provider_key == "ollama").limit(1)):
        catalog.append(get_adapter_class("ollama"))
    return {"categories": CATEGORIES, "providers": [cls.describe() for cls in catalog], "planned": PLANNED_ADAPTERS}


def _provider_groups():
    """Keep deployment endpoint configuration server-side, separate from public metadata."""
    settings = get_settings()
    groups = {}
    for key, fields in ENV_CREDENTIALS.items():
        if key == "bing_webmaster" and settings.shared_cloud:
            continue
        cls = get_adapter_class(key)
        name = {"gemini": "Gemini", "bing_webmaster": "Bing Webmaster Tools"}.get(key, cls.vendor)
        if name in groups:
            groups[name][0]["provider_keys"].append(key)
            continue
        variables = list(fields.values())
        present = list(env_credential_vars(key).values())
        config = {}
        if key in {"openai_compatible", "ollama"}:
            endpoint = deployment_endpoint(key)
            if endpoint:
                config["base_url"] = endpoint
            if key == "ollama":
                # Ollama's address stays in the deployment environment. Only its key can be saved here.
                variables.append("OLLAMA_BASE_URL")
                if endpoint:
                    present.append(variables[-1])
        configured = bool(resolved_credentials(None, cls, None, config, rotate=False))
        group = {"id": name, "name": name, "provider_keys": [key], "configured": configured,
                 "environment_variables": variables, "environment": present, "editable_variables": list(fields.values())}
        groups[name] = (group, config)
    return groups.values()


@system_router.get("/provider-status")
def provider_status(db: Session = Depends(system_db)):
    report = []
    for group, config in _provider_groups():
        key = group["provider_keys"][0]
        saved = system_credentials.saved_positions(tuple(group["editable_variables"]))
        # Entry 1 comes from the environment when it is set there. Entries saved here follow it.
        checks = [{**check, "source": "saved" if check["position"] in saved else "environment"}
                  for check in provider_checks.credential_checks(key, config)]
        report.append({**group, "paired": len(ENV_CREDENTIALS[key]) > 1,
                       "origins": system_credentials.origins(tuple(group["editable_variables"])),
                       "service": get_adapter_class(key).display_name, "checks": checks})
    by_id = {row["id"]: row for row in report}
    for group in provider_settings(db):
        if group["id"] not in by_id:
            row = {**group, "service": group["name"], "configured": True, "environment_variables": [],
                   "environment": [], "editable_variables": [], "paired": False, "checks": []}
            report.append(row)
            by_id[group["id"]] = row
        by_id[group["id"]]["editable"] = group
    return report


class CredentialChange(BaseModel):
    provider_key: str = Field(max_length=80)
    # New entries, each mapping an environment variable name to its value.
    add: list[dict[str, str]] = Field(default_factory=list, max_length=20)
    # Positions of saved entries to remove, as numbered in the provider report.
    remove: list[int] = Field(default_factory=list, max_length=50)


@system_router.put("/credentials", status_code=204)
def save_credentials(change: CredentialChange, db: Session = Depends(system_db)):
    """Add or remove saved deployment credentials. Values are write-only and are never returned."""
    variables = next((tuple(group["editable_variables"]) for group, _ in _provider_groups()
                      if change.provider_key in group["provider_keys"]), ())
    try:
        system_credentials.change(db, variables, change.add, change.remove)
    except system_credentials.Rejected as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from None


@system_router.post("/provider-status/{key}/{position}/test")
def test_provider_key(key: str, position: int):
    for group, config in _provider_groups():
        if key != group["provider_keys"][0]:
            continue
        result = provider_checks.check_credential(key, config, position)
        if result is not None:
            if result["status"] not in {"passed", "failed"}:
                raise HTTPException(409, "This credential is incomplete, unavailable or already being tested.")
            return result
    raise HTTPException(404, "Provider credential not found")


@system_router.get("/provider-settings")
def provider_settings(db: Session = Depends(system_db)):
    """Return only editable groups, without the deployment credential report."""
    # Keep existing configurations manageable after credentials are removed.
    saved = set(db.scalars(select(SystemProvider.provider_key).distinct()))
    groups = [group for group, _ in _provider_groups()]
    listed = {key for group in groups for key in group["provider_keys"]}
    editable = []
    for group in groups:
        keys = []
        for key in group["provider_keys"]:
            if key in LLM_PROVIDERS or key in NAMED_WEBSITE_CONNECTIONS:
                continue
            cls = get_adapter_class(key)
            if not (cls.config_fields or cls.requires_connection):
                continue
            if (key not in saved and not group["configured"]
                    and any(field.required for field in cls.credential_fields)):
                continue
            keys.append(key)
        if keys:
            editable.append({"id": group["id"], "name": group["name"], "provider_keys": keys})
    for key, cls in ADAPTERS.items():
        if (key not in listed and key not in NAMED_WEBSITE_CONNECTIONS and key not in LLM_PROVIDERS
                and not cls.credential_fields and cls.config_fields):
            editable.append({"id": key, "name": cls.display_name, "provider_keys": [key]})
    return editable


def _validate_input(key, credentials, config):
    if key == "rss" and set(config or {}) - {"fetch_full_text", "max_article_fetches"}:
        raise HTTPException(400, "Manage RSS feed URLs in brand settings.")
    secret_fields = {"credentials", "api_key", "api_token", "access_token", "password", "client_secret",
                     "refresh_token", "bearer_token", "apify_token", "app_password", "service_account_json"}
    if credentials or secret_fields.intersection(config or {}):
        raise HTTPException(400, "Provider credentials are managed by the deployment.")
    if key == "bing_webmaster" and get_settings().shared_cloud and (config or {}).get("auth_mode") != "oauth":
        raise HTTPException(400, "Connect Bing Webmaster Tools using OAuth.")


@router.get("/connections", response_model=list[ConnectionOut])
def list_connections(brand_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    stmt = select(ProviderConnection).where(ProviderConnection.provider_key.in_(NAMED_WEBSITE_CONNECTIONS)).order_by(ProviderConnection.category, ProviderConnection.created_at, ProviderConnection.id)
    conns = db.scalars(stmt).all()
    return [_out(c) for c in conns if brand_id is None or c.brand_id in (None, brand_id)]


@router.post("/connections", response_model=ConnectionOut, status_code=201)
def create_connection(body: ConnectionIn, db: Session = Depends(get_db)):
    if body.provider_key not in NAMED_WEBSITE_CONNECTIONS:
        raise HTTPException(403, "Only website logins can be managed here.")
    conn = _create_connection(body, db)
    db.commit()
    db.refresh(conn)
    return _out(conn)


def _create_connection(body: ConnectionIn, db: Session):
    _check_scope(body.brand_id)
    _validate_input(body.provider_key, body.credentials, body.config)
    if body.provider_key != "bing_webmaster" or body.config:
        raise HTTPException(400, "Connect this account using OAuth.")
    cls = get_adapter_class(body.provider_key)
    existing = next((c for c in db.scalars(select(ProviderConnection).where(
        ProviderConnection.provider_key == cls.key)).all() if (c.config or {}).get("auth_mode") != "oauth"), None)
    if existing is not None:
        return existing
    if not resolved_credentials(db, cls, db.info.get("account_id"), {}, rotate=False):
        raise HTTPException(400, "Bing credentials are unavailable.")
    conn = ProviderConnection(provider_key=cls.key, category=cls.category,
                              display_name=body.display_name or cls.display_name, config={})
    db.add(conn)
    return conn


@router.patch("/connections/{connection_id}", response_model=ConnectionOut)
def update_connection(connection_id: uuid.UUID, body: ConnectionUpdate, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id, with_for_update=True)
    if conn is None or conn.provider_key not in NAMED_WEBSITE_CONNECTIONS:
        raise HTTPException(404, "Connection not found")
    _update_connection(conn, body, db)
    db.commit()
    db.refresh(conn)
    return _out(conn)


def _update_connection(conn: ProviderConnection, body: ConnectionUpdate, db: Session):
    _check_scope(body.brand_id)
    _validate_input(conn.provider_key, body.credentials, {**(conn.config or {}), **(body.config or {})})
    if body.config:
        raise HTTPException(400, "Reconnect the website login to change authorization.")
    if body.display_name is not None:
        conn.display_name = body.display_name
    if body.is_enabled is not None:
        conn.is_enabled = body.is_enabled


class ConfigurationChange(BaseModel):
    provider_key: str
    connection_id: uuid.UUID | None = None
    config: dict[str, Any]
    is_enabled: bool | None = None


DEPLOYMENT_FIELDS = {"base_url", "pds", "request_url", "headers_json", "body_template", "method",
                     "auth_header", "links_url", "feeds"}


def _editable_fields(cls):
    return {field.key: field for field in cls.config_fields if field.key not in DEPLOYMENT_FIELDS}


def validate_fields(cls, config):
    fields = _editable_fields(cls)
    for name, value in config.items():
        field = fields.get(name)
        if not field:
            raise HTTPException(422, "Unknown or deployment-managed provider setting.")
        if field.type == "boolean":
            valid = type(value) is bool
        elif field.type == "number":
            valid = type(value) in (int, float) and -1e12 < value < 1e12 and math.isfinite(value)
        elif field.type == "select":
            valid = value in field.options
        elif field.type == "multiselect":
            valid = (isinstance(value, list) and value and len(set(value)) == len(value)
                     and all(isinstance(v, str) and v in field.options for v in value))
        else:
            valid = isinstance(value, str) and len(value) <= 4096
        if not valid:
            raise HTTPException(422, f"Invalid setting for {field.label}.")


@system_router.get("/system-connections")
def system_connections(db: Session = Depends(system_db)):
    editable = {key for group in provider_settings(db) for key in group["provider_keys"]}
    rows = db.scalars(select(SystemProvider).where(SystemProvider.provider_key.in_(editable))
                      .order_by(SystemProvider.created_at, SystemProvider.id))
    return [{"id": c.id, "provider_key": c.provider_key, "display_name": c.display_name,
             "is_enabled": c.is_enabled, "config": {k: v for k, v in c.config.items()
                                                   if k in _editable_fields(get_adapter_class(c.provider_key))}}
            for c in rows]


@system_router.put("/configurations", status_code=204)
def save_configurations(changes: list[ConfigurationChange], db: Session = Depends(system_db)):
    editable = {key for group in provider_settings(db) for key in group["provider_keys"]}
    try:
        for change in sorted(changes, key=lambda row: str(row.connection_id or "")):
            if change.provider_key not in editable:
                raise HTTPException(403, "This provider is unavailable for configuration.")
            cls = get_adapter_class(change.provider_key)
            validate_fields(cls, change.config)
            if change.connection_id is None:
                conn = SystemProvider(provider_key=cls.key, display_name=cls.display_name, config={})
                db.add(conn)
            else:
                conn = db.get(SystemProvider, change.connection_id, with_for_update=True)
                if conn is None or conn.provider_key != cls.key:
                    raise HTTPException(404, "Provider connection unavailable.")
            conn.config = {**conn.config, **change.config}
            conn.category = cls.category
            conn.status = "unverified"
            if change.is_enabled is not None:
                conn.is_enabled = change.is_enabled
            db.flush()
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Another connection already uses these settings. Reopen the drawer and try again.") from exc
    except HTTPException:
        db.rollback()
        raise


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key not in NAMED_WEBSITE_CONNECTIONS:
        raise HTTPException(404, "Connection not found")
    if conn.provider_key == "bing_webmaster":
        db.execute(update(Domain).where(Domain.bing_connection_id == conn.id)
                   .values(bing_connection_id=None, bing_site_url=None))
    if conn.provider_key in GOOGLE_PROVIDERS:
        _lock_grants(db, conn.account_id, conn.provider_key)
        fields = (Domain.gsc_connection_id, Domain.gsc_property) if conn.provider_key == "google_search_console" else (Domain.ga4_connection_id, Domain.ga4_property)
        binding, prop = fields
        db.execute(update(Domain).where(binding == conn.id).values({binding: None, prop: None}))
    db.delete(conn)
    db.commit()


@router.post("/connections/{connection_id}/check")
def check_connection(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key not in NAMED_WEBSITE_CONNECTIONS:
        raise HTTPException(404, "Connection not found")
    if conn.provider_key not in NAMED_WEBSITE_CONNECTIONS:
        raise HTTPException(400, "Only connected accounts can be tested.")
    with reserve(db, "provider_requests", 1, operation="connection_check"):
        return run_health_check(db, conn)


@router.post("/providers/{provider_key}/check")
def check_connectionless(provider_key: str, db: Session = Depends(get_db)):
    """Health check for bundled/public providers that need no stored credentials.

    One provider cannot answer for itself here: the crawler binary ships only in the crawl worker's image, so the
    API has nothing to execute. Rather than report a working deployment as broken, the last crawl that actually
    ran is used as the evidence — which is a better check anyway, since it proves the path end to end.
    """
    try:
        cls = get_adapter_class(provider_key)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if cls.requires_connection:
        raise HTTPException(400, "This provider requires a configured connection")
    adapter = build_connectionless_adapter(provider_key, account_id=db.info.get("account_id"), db=db)
    if provider_key == "siteone" and not adapter.installed():  # type: ignore[attr-defined]
        return _last_crawl_evidence(db)
    with reserve(db, "provider_requests", 1, operation="provider_check"):
        res = adapter.health_check()
    return {"ok": res.ok, "message": res.message, "details": res.details}


def _last_crawl_evidence(db: Session) -> dict[str, Any]:
    """What the most recent crawl proves about the out-of-process crawler."""
    run = db.scalars(select(CrawlRun).where(CrawlRun.finished_at.isnot(None))
                     .order_by(CrawlRun.started_at.desc()).limit(1)).first()
    if run is None:
        return {"ok": False, "details": {},
                "message": "Crawling runs in the crawler service and no crawl has completed yet — run “Run crawl & "
                           "audit” on a website to verify it."}
    age = datetime.now(UTC) - run.started_at
    return {"ok": True,
            "message": f"Runs in the crawler service · SiteOne {run.provider_version or 'unknown'} · last crawl "
                       f"{run.total_urls} URL(s), {age.days}d ago",
            "details": {"provider_version": run.provider_version, "total_urls": run.total_urls,
                        "last_crawl": run.started_at.isoformat()}}


# ------------------------------------------------------------------ Google Search Console helpers
@router.get("/connections/{connection_id}/gsc/sites")
def gsc_sites(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key != "google_search_console":
        raise HTTPException(404, "Search Console connection not found")
    try:
        return build_adapter(conn).list_sites()  # type: ignore[attr-defined]
    except ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc


def _google_conn(db: Session, connection_id: uuid.UUID) -> ProviderConnection:
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key not in GOOGLE_PROVIDERS:
        raise HTTPException(404, "Google connection not found")
    return conn


def _redirect_uri(vendor: str = "google") -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/api/integrations/{vendor}/oauth/callback"


@router.get("/google/status")
def google_status():
    """Whether the app-level Google OAuth client is configured (enables one-click Connect)."""
    s = get_settings()
    return {"configured": bool(s.google_oauth_client_id and s.google_oauth_client_secret), "redirect_uri": _redirect_uri(),
            "client_id": s.google_oauth_client_id}


@router.get("/bing/status")
def bing_status():
    settings = get_settings()
    return {"configured": bool(settings.bing_oauth_client_id and settings.bing_oauth_client_secret),
            "redirect_uri": _redirect_uri("bing")}


def _start_oauth(db: Session, provider_key: str, conn: ProviderConnection | None = None) -> dict[str, str]:
    now = datetime.now(UTC)
    state = secrets.token_urlsafe(32)
    if get_settings().shared_cloud:
        state = db.info["tenant_id"].hex + "." + secrets.token_urlsafe(22)
    bing = provider_key == "bing_webmaster"
    uri = _redirect_uri("bing" if bing else "google")
    if bing:
        try:
            url = bing_oauth.authorize_url(uri, state)
        except ProviderError as exc:
            raise HTTPException(400, str(exc)) from exc
    else:
        creds = google_client_credentials()
        if not creds["client_id"] or not creds["client_secret"]:
            raise HTTPException(400, "Configure the Google OAuth client first.")
        url = build_auth_url(creds["client_id"], uri, state, f"openid {get_adapter_class(provider_key).oauth_scope}")
    db.execute(delete(OAuthState).where(OAuthState.expires_at < now))
    db.add(OAuthState(state=state, provider_key=provider_key, connection_id=conn.id if conn else None,
                      account_id=db.info.get("account_id") or INITIAL_ACCOUNT, expires_at=now + OAUTH_STATE_TTL))
    db.commit()
    return {"auth_url": url, "redirect_uri": uri}


@router.get("/google/connect")
def google_connect(provider_key: str = Query(...), db: Session = Depends(get_db)):
    if provider_key not in GOOGLE_PROVIDERS:
        raise HTTPException(400, "Not a Google provider")
    return _start_oauth(db, provider_key)


@router.get("/bing/connect")
def bing_connect(db: Session = Depends(get_db)):
    return _start_oauth(db, "bing_webmaster")


@router.get("/connections/{connection_id}/bing/oauth/start")
def bing_oauth_start(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id)
    if not conn or conn.provider_key != "bing_webmaster" or conn.config.get("auth_mode") != "oauth":
        raise HTTPException(404, "Bing OAuth connection not found")
    return _start_oauth(db, conn.provider_key, conn)


@router.get("/connections/{connection_id}/google/oauth/start")
def google_oauth_start(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = _google_conn(db, connection_id)
    return _start_oauth(db, conn.provider_key, conn)


# Backwards-compatible alias
@router.get("/connections/{connection_id}/gsc/oauth/start")
def gsc_oauth_start(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    return google_oauth_start(connection_id, db)


@public_router.get("/google/oauth/callback")
def google_oauth_callback(code: str | None = None, state: str = Query(...), error: str | None = None, db: Session = Depends(get_db)):
    return _finish_oauth(db, "google", state, code, error)


@public_router.get("/bing/oauth/callback")
def bing_oauth_callback(state: str, code: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    return _finish_oauth(db, "bing", state, code, error)


def _connections_return(account_id: uuid.UUID, result: str) -> RedirectResponse:
    path = "/integrations/website-data-sources?" + result
    settings = get_settings()
    if settings.identity_mode == "directory":
        # A different tab may have switched accounts while the provider was open.
        path = "/api/auth/cloud/login?" + urlencode({"organization": account_id, "next": path})
    elif settings.shared_cloud and settings.public_base_url.rstrip("/") == settings.cloud_issuer.rstrip("/"):
        path = f"/dashboard/workspaces/{account_id}" + path
    return RedirectResponse(path, status_code=302)


def _finish_oauth(db, vendor, state, code, error):
    if get_settings().shared_cloud:
        from app.core.tenancy import bind_workspace
        try:
            bind_workspace(db, uuid.UUID(state.split(".")[0]))
        except ValueError:
            raise HTTPException(400, "Invalid OAuth state")
    allowed = ("bing_webmaster",) if vendor == "bing" else GOOGLE_PROVIDERS
    st = db.scalar(delete(OAuthState).where(OAuthState.state == state, OAuthState.provider_key.in_(allowed),
                   OAuthState.expires_at > datetime.now(UTC)).returning(OAuthState))
    if st is None:
        raise HTTPException(400, "Invalid or expired OAuth state. Click Connect again.")
    db.commit()
    db.info["account_id"] = st.account_id
    if error or not code:
        return _connections_return(st.account_id, "error=access_denied")
    reserve(db, "provider_requests", 1, operation="oauth_connect").settle(1)
    if st.connection_id:
        _lock_grants(db, st.account_id, st.provider_key)
        conn = db.get(ProviderConnection, st.connection_id, with_for_update=True)
        if conn is None or conn.provider_key != st.provider_key:
            raise HTTPException(404, "Connection not found")
    else:
        cls = get_adapter_class(st.provider_key)
        conn = ProviderConnection(account_id=st.account_id, provider_key=cls.key, display_name=cls.display_name,
                                  category=cls.category, config={"auth_mode": "oauth"})
    try:
        if vendor == "bing":
            values = bing_oauth.tokens(grant_type="authorization_code", code=code, redirect_uri=_redirect_uri("bing"))
        else:
            creds = google_client_credentials()
            token = exchange_code(creds["client_id"], creds["client_secret"], code, _redirect_uri())
            scopes = set(token.get("scope", "").split())
            service = get_adapter_class(st.provider_key)
            if service.oauth_scope not in scopes:
                raise ProviderError(f"Grant read-only access to {service.display_name} to connect this login.")
            subject = fetch_userinfo(token["access_token"]).get("sub")
            if not subject:
                raise ProviderError("Google did not return an account ID. Reconnect and grant access again.")
            values = {"refresh_token": token.get("refresh_token"), "google_subject": subject}
            saved = connection_credentials(conn)
            previous_subject = saved.get("google_subject")
            if previous_subject and previous_subject != subject:
                raise ProviderError("Reconnect with the original Google account or use Connect New.")
        if vendor == "bing":
            previous = bing_oauth.webmaster_id(decrypt_credentials(conn.credentials_encrypted))
            incoming = bing_oauth.webmaster_id(values)
            if not incoming:
                raise ProviderError("Bing did not identify the signed-in login. Authorize again to connect it.")
            values["bing_subject"] = incoming
            if previous and incoming != previous:
                raise ProviderError("Reconnect with the original Bing account or use Connect New.")
            existing = _matching_grant(db, st.provider_key, values, True)
            if existing:
                if st.connection_id and existing.id != st.connection_id:
                    raise ProviderError("This provider account is already connected in another row.")
                conn = existing
    except ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not values.get("refresh_token"):
        raise HTTPException(400, "Authorization did not return a refresh token. Grant access again.")
    if vendor == "google":
        conn = _save_google_login(db, st.provider_key, values, True, conn if st.connection_id else None)
    else:
        conn.config = {**(conn.config or {}), "auth_mode": "oauth"}
        upsert_credentials(conn, values)
        db.add(conn)
    db.commit()
    result = run_health_check(db, conn)
    # Authorization discovers choices only. Each website opts in from its brand settings.
    if vendor == "google" and result["ok"]:
        options = _property_options(conn)
        if not options["error"]:
            db.execute(update(ProviderConnection).where(ProviderConnection.id == conn.id,
                       ProviderConnection.updated_at == conn.updated_at).values(property_options=options["options"]))
            db.commit()
    return _connections_return(st.account_id, f"connected={conn.provider_key}")


@router.get("/connections/{connection_id}/ga4/properties")
def ga4_properties(connection_id: uuid.UUID, db: Session = Depends(get_db)):
    conn = db.get(ProviderConnection, connection_id)
    if conn is None or conn.provider_key != "google_analytics_4":
        raise HTTPException(404, "Google Analytics connection not found")
    try:
        return build_adapter(conn).list_properties()  # type: ignore[attr-defined]
    except ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc


def _property_options(conn: ProviderConnection | None) -> dict[str, Any]:
    """What a Google connection could be pointed at, in a form a dropdown can show.

    Listing goes through the live API, so it can fail for reasons the operator needs to see (consent revoked, the
    Admin API not enabled). That is returned as `error` rather than raised: the other provider's list, and the
    bindings already stored, are still worth rendering.
    """
    if conn is None:
        return {"connected": False, "connection_id": None, "scope": None, "error": None, "options": []}
    out: dict[str, Any] = {"connected": True, "connection_id": str(conn.id),
                           "scope": "brand" if conn.brand_id else "global", "error": None, "options": []}
    try:
        adapter = build_adapter(conn)
        if conn.provider_key == "bing_webmaster":
            out["options"] = adapter.site_options()
        elif conn.provider_key == "google_search_console":
            for site in adapter.list_sites():  # type: ignore[attr-defined]
                url = site.get("siteUrl") or ""
                if not url or site.get("permissionLevel") == "siteUnverifiedUser":
                    continue
                domain_property = url.startswith("sc-domain:")
                out["options"].append({"value": url, "label": url.removeprefix("sc-domain:"),
                                       "detail": " · ".join(filter(None, ["domain property" if domain_property else "URL prefix",
                                                                          site.get("permissionLevel")]))})
        else:
            # Hosts come from the data streams and are what actually distinguishes two properties with the same
            # name. They cost one request per property, so a failure here just drops the hint.
            properties = adapter.list_properties()  # type: ignore[attr-defined]
            hosts: dict[str, list[str]] = {}
            try:
                for stream in adapter.list_web_streams(properties=properties):  # type: ignore[attr-defined]
                    if stream.get("host"):
                        hosts.setdefault(stream["property"], []).append(stream["host"])
            except Exception:  # noqa: BLE001 — the labels are a nicety
                pass
            for prop in properties:
                name = prop.get("property") or ""
                numeric = name.removeprefix("properties/")
                if not numeric:
                    continue
                out["options"].append({"value": numeric, "label": prop.get("display_name") or numeric,
                                       "account_id": prop.get("account_id") or None,
                                       "hosts": sorted(set(hosts.get(name, []))),
                                       "detail": " · ".join(filter(None, [prop.get("account"),
                                                                          ", ".join(sorted(set(hosts.get(name, []))))]))})
    except Exception as exc:  # noqa: BLE001 — surfaced in the response
        out["error"] = str(exc)
    out["options"].sort(key=lambda o: o["label"].lower())
    return out


@router.post("/property-bindings/refresh")
def refresh_property_options(db: Session = Depends(get_db)):
    connections = db.scalars(select(ProviderConnection).where(
        ProviderConnection.provider_key.in_(NAMED_WEBSITE_CONNECTIONS), ProviderConnection.is_enabled.is_(True)
    ).order_by(ProviderConnection.id)).all()
    errors = []
    for conn in connections:
        with reserve(db, "provider_requests", 1, operation="property_discovery"):
            result = _property_options(conn)
        # Keep saved selections and cached choices on discovery failure, but flag the connection.
        if result["error"]:
            errors.append(f"{conn.display_name}: {result['error']}")
            changes = {"status": "error", "last_error": result["error"][:2000]}
        else:
            changes = {"property_options": result["options"], "status": "healthy", "last_error": None}
        db.execute(update(ProviderConnection).where(ProviderConnection.id == conn.id,
                   ProviderConnection.updated_at == conn.updated_at).values(**changes, last_checked_at=datetime.now(UTC))
                   .execution_options(synchronize_session=False))
    db.commit()
    return {"errors": errors}


@router.get("/property-bindings")
def property_bindings(db: Session = Depends(get_db), domain_id: uuid.UUID | None = None):
    stmt = select(Domain, Brand.brand_name).join(Brand, Brand.id == Domain.brand_id).where(
        Domain.role == "primary", Domain.is_active.is_(True))
    if domain_id is not None:
        stmt = stmt.where(Domain.id == domain_id)
    domains = db.execute(stmt.order_by(Brand.brand_name, Domain.hostname)).all()
    providers = {}
    for key in (*GOOGLE_PROVIDERS, "bing_webmaster"):
        options = []
        connections = db.scalars(select(ProviderConnection).options(undefer(ProviderConnection.property_options)).where(
            ProviderConnection.provider_key == key, ProviderConnection.is_enabled.is_(True)
        ).order_by(ProviderConnection.created_at, ProviderConnection.id)).all()
        for conn in connections:
            for option in conn.property_options or []:
                options.append({**option, "connection_id": str(conn.id), "connection_name": conn.display_name})
        providers[key] = {"connected": bool(connections), "error": None, "options": options,
                          "needs_refresh": any(c.property_options is None for c in connections)}
    return {"domains": [{"id": d.id, "brand_name": brand_name, "hostname": d.hostname, "base_url": d.base_url,
                         "gsc_property": d.gsc_property, "ga4_property": d.ga4_property, "bing_site_url": d.bing_site_url, "bing_connection_id": d.bing_connection_id,
                         "gsc_connection_id": d.gsc_connection_id, "ga4_connection_id": d.ga4_connection_id}
                        for d, brand_name in domains], "providers": providers}


class BindingUpdate(BaseModel):
    field: Literal["gsc_property", "ga4_property", "bing_site_url", "bing_connection_id"]
    value: str | None = Field(max_length=500)
    connection_id: uuid.UUID | None = None


@router.patch("/property-bindings/{domain_id}", status_code=204)
def set_binding(domain_id: uuid.UUID, body: BindingUpdate, db: Session = Depends(get_db)):
    domain = db.get(Domain, domain_id)
    if domain is None or domain.role != "primary":
        raise HTTPException(404, "Website not found")
    if body.field == "bing_connection_id":
        if body.connection_id:
            conn = db.get(ProviderConnection, body.connection_id)
            if not conn or conn.provider_key != "bing_webmaster" or not conn.is_enabled:
                raise HTTPException(400, "Choose an enabled Bing connection")
        domain.bing_connection_id = body.connection_id
        db.commit()
        return
    if body.field == "bing_site_url" and "connection_id" in body.model_fields_set:
        if body.value and body.connection_id:
            conn = db.get(ProviderConnection, body.connection_id)
            if not conn or conn.provider_key != "bing_webmaster" or not conn.is_enabled:
                raise HTTPException(400, "Choose an enabled Bing connection")
            if not any(o["value"] == body.value for o in conn.property_options or []):
                raise HTTPException(400, "Reload properties and choose a verified Bing site")
        domain.bing_connection_id = body.connection_id if body.value else None
    if body.field != "bing_site_url":
        key = "google_search_console" if body.field == "gsc_property" else "google_analytics_4"
        if body.value:
            conn = db.get(ProviderConnection, body.connection_id) if body.connection_id else None
            if not conn or conn.provider_key != key or not conn.is_enabled:
                raise HTTPException(400, "Choose an enabled Google connection for this property")
            if not any(o["value"] == body.value for o in conn.property_options or []):
                raise HTTPException(400, "Reload properties and choose a property from this Google account")
            if body.field == "ga4_property" and len(body.value) > 100:
                raise HTTPException(400, "Analytics property ID is too long")
        setattr(domain, body.field.replace("_property", "_connection_id"), body.connection_id if body.value else None)
    setattr(domain, body.field, body.value or None)
    db.commit()


def _analyst_connections(db, lock=False):
    from app.intelligence.analyst import ANALYST_PROVIDERS
    stmt = select(SystemProvider).where(SystemProvider.provider_key.in_(ANALYST_PROVIDERS)).order_by(
        SystemProvider.created_at, SystemProvider.id)
    return db.scalars(stmt.with_for_update() if lock else stmt).all()


@system_router.get("/analyst-options")
def analyst_options(db: Session = Depends(system_db)):
    return [{"id": c.id, "display_name": c.display_name, "model": c.analysis_model_choice or c.config.get("analysis_model") or c.config.get("model"),
             "is_default": is_preferred_analyst(c)} for c in _analyst_connections(db) if c.is_enabled]


class AnalystChoice(BaseModel):
    connection_id: uuid.UUID | None


@system_router.put("/analyst", status_code=204)
def set_analyst(body: AnalystChoice, db: Session = Depends(system_db)):
    connections = _analyst_connections(db, lock=True)
    if body.connection_id and not any(c.id == body.connection_id and c.is_enabled for c in connections):
        raise HTTPException(400, "Choose an enabled AI analyst connection")
    for c in connections:
        if c.id == body.connection_id:
            config = get_adapter_class(c.provider_key)(config=c.config).config
            c.analysis_model_choice = c.analysis_model_choice or config.get("analysis_model") or config.get("model")
        else:
            c.analysis_model_choice = ""
    db.commit()


status_router.include_router(system_router)
