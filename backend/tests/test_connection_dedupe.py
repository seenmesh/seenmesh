"""Adding a connection that is already there must edit it, not leave a second copy behind.

Two rows for the same provider with the same settings are one connection added twice: every collection task
enumerates both and the vendor bills for both sets of identical calls.
"""
import os
import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api.routes.integrations import create_connection, update_connection, delete_connection
from app.models import ProviderConnection
from app.schemas.integrations import ConnectionIn, ConnectionUpdate

SERP_CONFIG = {"gl": "us", "engine": "google", "serp_depth": 100}


def _conn(config: dict, provider_key: str = "serpapi_serp") -> ProviderConnection:
    now = datetime.now(UTC)
    return ProviderConnection(id=uuid.uuid4(), brand_id=None, provider_key=provider_key, category="search_data",
                              display_name="SerpApi", config=config, status="healthy", is_enabled=True,
                              last_checked_at=None, last_error=None, created_at=now, updated_at=now)


def _db(rows: list[ProviderConnection]) -> MagicMock:
    db = MagicMock()
    db.info = {}
    db.get.return_value = None
    db.scalars.return_value.all.return_value = rows
    return db


def test_customer_routes_cannot_create_or_modify_non_website_connections():
    existing = _conn(SERP_CONFIG)
    db = _db([existing])
    db.get.return_value = existing
    with pytest.raises(HTTPException) as exc:
        create_connection(ConnectionIn(provider_key="serpapi_serp", config=SERP_CONFIG), db)
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        update_connection(existing.id, ConnectionUpdate(display_name="Renamed"), db)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        delete_connection(existing.id, db)
    assert exc.value.status_code == 404
    db.commit.assert_not_called()


@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires disposable PostgreSQL")
def test_system_surfaces_have_unique_settings(monkeypatch):
    from app.api.routes.integrations import ConfigurationChange, save_configurations
    from app.core.config import get_settings
    from app.core.db import get_engine
    from app.models.provider import SystemProvider
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    monkeypatch.setattr(get_settings(), "serpapi_api_key", "fixture")
    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint") as db:
                from app.api.routes.llm_settings import ModelChoices, llm_settings, save_llm_settings

                def choose(*names):
                    save_llm_settings(ModelChoices(analyst=None, manage_serpapi=True, visibility=[
                        {"source": "serpapi_ai", "model": name} for name in names]), db)

                overview, copilot = "google_ai_overview", "bing_copilot"
                with pytest.raises(HTTPException) as exc:
                    save_configurations([ConfigurationChange(provider_key="serpapi_ai", config={"surface": copilot})], db)
                assert exc.value.status_code == 403
                legacy = SystemProvider(provider_key="serpapi_ai", category="ai", display_name="SerpApi",
                                        config={"surface": overview, "location": "Austin", "timeout_seconds": 91})
                db.add(legacy)
                db.commit()
                original_id = legacy.id
                assert llm_settings(db)["visibility"] == [{"source": "serpapi_ai", "model": overview}]
                choose(overview, copilot)
                choose(overview, copilot)
                assert len(list(db.scalars(select(SystemProvider)))) == 2
                with pytest.raises(HTTPException, match="once"):
                    choose(copilot, copilot)
                choose(copilot)
                assert not legacy.is_enabled
                assert llm_settings(db)["visibility"] == [{"source": "serpapi_ai", "model": copilot}]
                choose()
                assert not db.scalars(select(SystemProvider).where(SystemProvider.is_enabled)).all()
                choose(overview)
                assert legacy.is_enabled and legacy.id == original_id
                assert legacy.config == {"surface": overview, "location": "Austin", "timeout_seconds": 91}
                save_llm_settings(ModelChoices(analyst=None, visibility=[]), db)
                assert legacy.is_enabled  # Forms opened before the rollout do not manage SerpApi.
                assert len(list(db.scalars(select(SystemProvider)))) == 2
        finally:
            transaction.rollback()


def test_website_grants_match_provider_identity_only():
    from app.api.routes.integrations import _matching_grant
    from app.core.secrets import encrypt_credentials

    google = _conn({"auth_mode": "oauth"}, "google_search_console")
    google.credentials_encrypted = encrypt_credentials({"google_subject": "google-123", "refresh_token": "first"})
    db = _db([google])
    assert _matching_grant(db, google.provider_key, {"google_subject": "google-123", "refresh_token": "new"}, True) is google
    assert _matching_grant(db, google.provider_key, {"google_subject": "google-456"}, True) is None

    bing = _conn({}, "bing_webmaster")
    bing.credentials_encrypted = encrypt_credentials({"api_key": "sample-key"})
    assert _matching_grant(_db([bing]), bing.provider_key, {"api_key": "sample-key"}, False) is None
    assert _matching_grant(_db([bing]), bing.provider_key, {"api_key": "different-key"}, False) is None
