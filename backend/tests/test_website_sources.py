"""Brand summaries never need a live provider request or another brand's property list."""
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.deps import Principal
from app.api.routes import brands, integrations
from app.core.db import get_engine, session_scope
from app.models import Base, Brand, Domain, ProviderConnection


@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires PostgreSQL")
def test_property_assignment_and_brand_status():
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        account = uuid4()
        db.info["account_id"] = account
        sites = [Domain(brand=Brand(name=n, slug=n, brand_name=n), hostname=n + ".test",
                        base_url=f"https://{n}.test") for n in ("one", "two")]
        db.add_all(sites)
        keys = ("google_analytics_4", "google_search_console", "bing_webmaster")
        values = ("123", "sc-domain:one.test", "https://one.test/")
        ga, gsc, bing = grants = [
            ProviderConnection(provider_key=key, display_name="Private login", category="analytics", status="healthy",
                               property_options=[{"value": value, "label": "Private property"}])
            for key, value in zip(keys, values)
        ]
        db.add_all(grants)
        db.commit()

        def status():
            rows = brands.list_brands(db, Principal(is_system=True, account_id=account))
            assert len(rows) == 2 and "Private" not in str(rows)
            return {row.slug: row.website_sources for row in rows}

        assert status()["one"] == dict.fromkeys(keys, "missing")
        bindings = integrations.property_bindings(db, sites[0].id)
        assert [d["id"] for d in bindings["domains"]] == [sites[0].id]
        with pytest.raises(HTTPException, match="Reload properties"):
            integrations.set_binding(sites[0].id, integrations.BindingUpdate(
                field="ga4_property", value="456", connection_id=ga.id), db)
        for field, conn, value in zip(("ga4_property", "gsc_property", "bing_site_url"), grants, values):
            integrations.set_binding(sites[0].id, integrations.BindingUpdate(
                field=field, value=value, connection_id=conn.id), db)
        assert status() == {"one": dict.fromkeys(keys, "ready"), "two": dict.fromkeys(keys, "missing")}
        ga.property_options = [{"value": "123", "hosts": ["other.test"]}]
        gsc.property_options = []
        bing.is_enabled = False
        db.commit()
        assert status()["one"] == dict.fromkeys(keys, "check")
        ga.property_options = [{"value": "123", "hosts": ["www.one.test"]}]
        gsc.property_options = [{"value": "sc-domain:one.test"}]
        gsc.status = "error"
        db.commit()
        assert status()["one"][keys[0]] == "ready"
        assert status()["one"][keys[1]] == "check"
        integrations.set_binding(sites[0].id, integrations.BindingUpdate(field="ga4_property", value=None), db)
        assert status()["one"][keys[0]] == "missing"
        assert sites[0].ga4_connection_id is None
