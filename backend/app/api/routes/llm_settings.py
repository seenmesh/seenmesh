"""Installation-wide model choices for analysis, brand chat and AI visibility."""
import hmac
import json

from collections import defaultdict
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.ai.serpapi_surfaces import SURFACES, SerpApiAISurfacesAdapter
from app.adapters.base import ProviderError
from app.adapters.registry import get_adapter_class
from app.core.config import get_settings
from app.api.system_db import system_db
from app.intelligence.analyst import ANALYST_PROVIDERS
from app.models.provider import SystemProvider, SystemModelCatalog
from app.services.credential_lists import credential_group
from app.services.providers import deployment_config, is_preferred_analyst, resolved_credentials
from app.services.model_catalog import list_models
from app.tasks.geo import prefer_surfaces

router = APIRouter()
SERPAPI = SerpApiAISurfacesAdapter.key
MODEL_APIS = ("openai", "claude", "gemini", "openrouter", "perplexity", "openai_compatible", "ollama")
PROVIDERS = (*MODEL_APIS, SERPAPI)
ModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ModelChoice(BaseModel):
    source: str
    model: ModelName


class SamplingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temperature: float = Field(ge=0, le=2, strict=True)
    grounding: StrictBool | None = None


GROUNDING_FIELDS = {"openai": "web_search", "gemini": "google_search"}


class VisibilityChoice(ModelChoice):
    model_config = ConfigDict(from_attributes=True)
    sampling: SamplingSettings | None = None


class ModelChoices(BaseModel):
    analyst: ModelChoice | None
    chat: ModelChoice | None = None
    visibility: list[VisibilityChoice]
    # Older forms and installations without a key omit SerpApi entirely.
    manage_serpapi: StrictBool = False
    # Older editors can still update provider defaults. New editors send settings per selection.
    sampling: dict[str, SamplingSettings] = Field(default_factory=dict)


@dataclass
class Source:
    key: str
    config: dict
    label: str
    conn: SystemProvider | None
    available: bool


def _sources(db, connections):
    sources = {}
    for key in MODEL_APIS:
        cls = get_adapter_class(key)
        name = "Gemini" if key == "gemini" else cls.vendor
        saved = [c for c in connections if c.provider_key == key]
        for conn in saved:
            if conn.is_enabled:
                config = deployment_config(key, conn.config or {})
                label = name
                if len(saved) > 1 or conn.display_name != cls.display_name:
                    label += f" · {conn.display_name} · {str(conn.id)[:8]}"
                creds = resolved_credentials(db, cls, None, config, rotate=False)
                sources[str(conn.id)] = Source(key, config, label, conn, bool(creds) or (key == "ollama" and not get_settings().shared_cloud))

        candidates = [{}]
        if key in {"openai_compatible", "ollama"}:
            endpoint = getattr(get_settings(), key + "_base_url").strip().rstrip("/")
            candidates = [{"base_url": endpoint}] if endpoint else []
        existing_groups = {credential_group(cls, deployment_config(key, c.config)) for c in saved}
        for config in candidates:
            group = credential_group(cls, config)
            if group in existing_groups:
                continue
            creds = resolved_credentials(db, cls, None, config, rotate=False)
            available = bool(creds) or (key == "ollama" and not get_settings().shared_cloud)
            label = name
            sources["new:" + group] = Source(key, config, label, None, available)
    return sources


def _connections(db, lock=False):
    stmt = select(SystemProvider).where(SystemProvider.category == "ai").order_by(SystemProvider.created_at, SystemProvider.id)
    return db.scalars(stmt.with_for_update() if lock else stmt).all()


def _serpapi_available(db):
    return bool(resolved_credentials(db, SerpApiAISurfacesAdapter, None, {}, rotate=False))


def _surface(conn):
    return conn.config.get("surface") or "google_ai_overview"


def _save_surfaces(db, connections, selected):
    # Reuse existing rows, including their location, timeout and observation history.
    # Prefer an active row when legacy settings have several rows for one surface.
    remaining = set(selected)
    for conn in sorted(connections, key=lambda c: not c.is_enabled):
        if conn.provider_key != SERPAPI:
            continue
        surface = _surface(conn)
        conn.is_enabled = surface in remaining
        if conn.is_enabled:
            conn.visibility_models = None  # One sample per surface, no model override.
            remaining.remove(surface)
    for surface in selected:
        if surface in remaining:
            db.add(SystemProvider(provider_key=SERPAPI, category="ai",
                                  display_name=SerpApiAISurfacesAdapter.display_name, config={"surface": surface}))


@router.get("/llm-settings")
def llm_settings(db: Session = Depends(system_db)):
    connections = _connections(db)
    active, _ = prefer_surfaces([c for c in connections if c.is_enabled])
    options, visibility, analyst, chat = [], [], None, None
    for source, item in _sources(db, connections).items():
        config = get_adapter_class(item.key)(config=item.config).config
        conn = item.conn
        model = config.get("model") or ""
        analysis = (conn.analysis_model_choice if conn else None) or config.get("analysis_model") or model
        selected = conn.visibility_models if conn else []
        if selected is None:
            selected = [model] if conn in active and model else []
        sampling = {"temperature": config["temperature"]}
        if field := GROUNDING_FIELDS.get(item.key):
            sampling["grounding"] = config[field]
        options.append({"sampling": sampling, "id": source, "label": item.label, "provider": item.key, "available": item.available,
                        "can_analyze": item.key in ANALYST_PROVIDERS, "model": model, "analysis_model": analysis})
        if conn and conn.chat_model_choice:
            chat = {"source": source, "model": conn.chat_model_choice}
        if conn and is_preferred_analyst(conn):
            analyst = {"source": source, "model": analysis}
        overrides = config.get("visibility_sampling", {})
        for model_id in selected:
            choice = {"source": source, "model": model_id}
            if model_id in overrides:
                choice["sampling"] = {**sampling, **overrides[model_id]}
            visibility.append(choice)
    if _serpapi_available(db):
        options.append({"id": SERPAPI, "provider": SERPAPI, "label": SerpApiAISurfacesAdapter.vendor,
                        "available": True, "can_analyze": False, "model": "", "analysis_model": "",
                        "fixed_models": SURFACES})
        enabled = {_surface(c) for c in active if c.provider_key == SERPAPI and c.visibility_models != []}
        visibility.extend({"source": SERPAPI, "model": key} for key in SURFACES if key in enabled)
    return {"options": options, "analyst": analyst, "chat": chat, "visibility": visibility}


@router.get("/llm-settings/models")
def model_catalog(source: str, refresh: bool = False, db: Session = Depends(system_db)):
    item = _sources(db, _connections(db)).get(source)
    if not item or not item.available:
        raise HTTPException(404, "Provider connection unavailable.")
    cls = get_adapter_class(item.key)
    credentials = resolved_credentials(db, cls, None, item.config, rotate=False)
    adapter = cls(credentials=credentials, config=item.config)
    identity = json.dumps([item.key, adapter.config.get("base_url"), credentials], sort_keys=True)
    fingerprint = hmac.digest(get_settings().app_secret_key.encode(), identity.encode(), "sha256").hex()
    cached = db.get(SystemModelCatalog, fingerprint)
    if cached is not None and cached.models and not refresh:
        return cached.models
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"model-catalog:{fingerprint}"})
    cached = db.get(SystemModelCatalog, fingerprint, populate_existing=True)
    if cached is not None and cached.models and not refresh:
        return cached.models
    try:
        models = list_models(adapter)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, ProviderError):
        raise HTTPException(502, "Could not load models from this provider. Check its credentials or enter a model ID.") from None
    if cached is None:
        db.add(SystemModelCatalog(fingerprint=fingerprint, models=models))
    else:
        cached.models = models
    db.commit()
    return models


@router.put("/llm-settings", status_code=204)
def save_llm_settings(body: ModelChoices, db: Session = Depends(system_db)):
    # Also serialize initial setup when the installation has no connection rows to lock yet.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "llm-settings"})
    connections = _connections(db, lock=True)
    sources = _sources(db, connections)
    models = defaultdict(list)
    overrides = defaultdict(dict)
    for choice in body.visibility:
        if choice.model in models[choice.source]:
            raise HTTPException(422, "Choose each visibility model once per provider connection.")
        models[choice.source].append(choice.model)
        if choice.sampling is not None:
            if choice.source == SERPAPI:
                raise HTTPException(422, "SerpApi does not support sampling settings.")
            overrides[choice.source][choice.model] = choice.sampling.model_dump(exclude_none=True)
    surfaces = models.pop(SERPAPI, [])
    if surfaces or body.manage_serpapi:
        if not _serpapi_available(db):
            raise HTTPException(409, "SerpApi is unavailable. Reopen AI models.")
        if any(key not in SURFACES for key in surfaces):
            raise HTTPException(422, "Choose a supported SerpApi service.")
    if SERPAPI in body.sampling or any(c and c.source == SERPAPI for c in (body.analyst, body.chat)):
        raise HTTPException(422, "SerpApi is only available for AI visibility.")
    chosen = set(models) | set(body.sampling)
    for choice in (body.analyst, body.chat):
        if choice:
            chosen.add(choice.source)
    for source in chosen:
        item = sources.get(source)
        if not item or not item.available:
            raise HTTPException(409, "A selected provider is unavailable. Check its credentials and reopen AI models.")
    for source, by_model in overrides.items():
        if sources[source].key not in GROUNDING_FIELDS and any("grounding" in s for s in by_model.values()):
            raise HTTPException(422, "This provider does not support search grounding.")
    for source, settings in body.sampling.items():
        if settings.grounding is not None and sources[source].key not in GROUNDING_FIELDS:
            raise HTTPException(422, "This provider does not support search grounding.")
    for choice in (body.analyst, body.chat):
        if choice and sources[choice.source].key not in ANALYST_PROVIDERS:
            raise HTTPException(422, "Analysis and brand chat require a provider that supports tool calling.")
    for source, item in sources.items():
        conn = item.conn
        if conn is None:
            if source not in chosen:
                continue
            cls = get_adapter_class(item.key)
            conn = SystemProvider(provider_key=item.key, category="ai",
                                  display_name=cls.display_name, config={})
            db.add(conn)
        if settings := body.sampling.get(source):
            updates = {"temperature": settings.temperature}
            if settings.grounding is not None:
                updates[GROUNDING_FIELDS[item.key]] = settings.grounding
            conn.config = {**conn.config, **updates}
        conn.analysis_model_choice = body.analyst.model if body.analyst and body.analyst.source == source else ""
        if "chat" in body.model_fields_set:
            conn.chat_model_choice = body.chat.model if body.chat and body.chat.source == source else None
        # Keep settings for surviving choices when an older client omits them.
        # A removed model must not affect a later selection with the same name.
        previous = conn.config.get("visibility_sampling", {})
        if previous or source in overrides:
            by_model = {m: previous[m] for m in models[source] if m in previous}
            by_model.update(overrides[source])
            config = dict(conn.config)
            if by_model:
                config["visibility_sampling"] = by_model
            else:
                config.pop("visibility_sampling", None)
            conn.config = config
        conn.visibility_models = models[source]
    for conn in connections:
        if not conn.is_enabled and conn.provider_key in MODEL_APIS:
            conn.analysis_model_choice = ""
            if "chat" in body.model_fields_set:
                conn.chat_model_choice = None
            conn.visibility_models = []
    if surfaces or body.manage_serpapi:
        _save_surfaces(db, connections, surfaces)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "The provider configuration changed. Reopen AI models and try again.") from exc
