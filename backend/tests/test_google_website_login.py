"""Website services request, store, and test independent Google grants."""
import os
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.routes import integrations
from app.core.db import get_engine, session_scope
from app.models import Base, Brand, Domain, ProviderConnection
from app.services.providers import GOOGLE_PROVIDERS, build_adapter

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires PostgreSQL")


@pytest.mark.parametrize("first", GOOGLE_PROVIDERS)
def test_independent_google_grants(monkeypatch, first):
    Base.metadata.create_all(get_engine())
    account = uuid4()
    monkeypatch.setattr(integrations, "google_client_credentials", lambda *args: {"client_id": "app", "client_secret": "secret"})
    monkeypatch.setattr(integrations, "exchange_code", lambda client, secret, code, uri: {
        "access_token": "access", "refresh_token": code, "scope": integrations.get_adapter_class(code).oauth_scope})
    monkeypatch.setattr(integrations, "fetch_userinfo", lambda token: {"sub": "signed-in-user"})
    monkeypatch.setattr(integrations, "run_health_check", lambda *args: {"ok": True})
    monkeypatch.setattr(integrations, "_auto_match_properties", lambda *args: {"matched": [], "unmatched": []})
    monkeypatch.setattr(integrations, "_property_options", lambda conn: {"error": None, "options": [{"value": conn.provider_key}]})

    with session_scope() as db:
        db.info["account_id"] = account
        other, = [key for key in GOOGLE_PROVIDERS if key != first]
        ids = {}
        for key in (first, other, first):
            authorization = integrations._start_oauth(db, key)
            query = parse_qs(urlsplit(authorization["auth_url"]).query)
            assert set(query["scope"][0].split()) == {"openid", integrations.get_adapter_class(key).oauth_scope}
            redirect = integrations._finish_oauth(db, "google", query["state"][0], key, None)
            assert redirect.headers["location"] == f"/connections?connected={key}"
            services = db.scalars(select(ProviderConnection).where(ProviderConnection.account_id == account)).all()
            for service in services:
                assert build_adapter(service).credentials["refresh_token"] == service.provider_key
                assert service.property_options == [{"value": service.provider_key}]
            row, = [c for c in services if c.provider_key == key]
            assert ids.setdefault(key, row.id) == row.id
            assert len(services) == len(ids)
        state = parse_qs(urlsplit(integrations._start_oauth(db, first)["auth_url"]).query)["state"][0]
        with pytest.raises(HTTPException, match="Grant read-only access"):
            integrations._finish_oauth(db, "google", state, other, None)
        brand = Brand(account_id=account, name="Example", brand_name="Example", slug="example")
        domain = Domain(brand=brand, hostname="example.test", base_url="https://example.test",
                        gsc_connection_id=ids["google_search_console"], gsc_property="sc-domain:example.test",
                        ga4_connection_id=ids["google_analytics_4"], ga4_property="42")
        db.add(domain)
        db.commit()
        integrations.delete_connection(ids[first], db)
        db.refresh(domain)
        assert domain.gsc_property == (None if first == "google_search_console" else "sc-domain:example.test")
        assert domain.ga4_property == (None if first == "google_analytics_4" else "42")
        assert build_adapter(db.get(ProviderConnection, ids[other])).credentials["refresh_token"] == other
