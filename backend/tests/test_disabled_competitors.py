"""A disabled competitor keeps its history but drops out of reports, new work and discovery."""
import importlib.util
import os
import uuid
from pathlib import Path
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.routes.brands import update_competitor
from app.core.db import get_engine
from app.intelligence import data as D
from app.models import AIAnswerMention, AIAnswerObservation, Brand, Competitor, Domain, PromptDefinition, RankedKeyword
from app.schemas.brand import CompetitorOut, CompetitorUpdate
from app.intelligence.scorecard import _keyword_gap
from app.services.competitors import existing_keys


@pytest.fixture
def workspace():
    if os.environ.get("RUN_DB_TESTS") != "1":
        pytest.skip("requires migrated PostgreSQL")
    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                account = db.info["account_id"] = uuid.uuid4()
                brand = Brand(account_id=account, name="Test", brand_name="Test", slug=uuid.uuid4().hex)
                db.add(brand)
                db.flush()
                yield db, brand
        finally:
            transaction.rollback()


def test_disabled_competitor_leaves_reports_and_stays_known(workspace):
    db, brand = workspace
    prompt = PromptDefinition(brand_id=brand.id, text="Example prompt")
    kept, paused = (Competitor(brand_id=brand.id, name=name, aliases=[]) for name in ("Kept", "Paused"))
    db.add_all([prompt, kept, paused])
    db.flush()
    assert kept.is_active and CompetitorOut.model_validate(kept).is_active
    db.add_all([Domain(brand_id=brand.id, hostname="test.example", base_url="https://test.example", role="primary"),
                Domain(brand_id=brand.id, hostname="kept.example", base_url="https://kept.example", role="competitor",
                       competitor_id=kept.id),
                Domain(brand_id=brand.id, hostname="www.Paused.example", base_url="https://www.paused.example",
                       role="competitor", competitor_id=paused.id)])
    run = uuid.uuid4()
    obs = AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=run, provider_key="openai", model="m",
                              language="en", country="US", sample_index=0, observed_at=datetime.now(UTC),
                              brand_mentioned=False, own_domain_cited=False, answer_text="answer")
    db.add(obs)
    db.flush()
    for competitor in (kept, paused):
        db.add(AIAnswerMention(brand_id=brand.id, observation_id=obs.id, entity_type="competitor",
                               entity_name=competitor.name, competitor_id=competitor.id))
    today = date.today()
    for host, own, keyword in (("test.example", True, "shared"), ("kept.example", False, "shared"),
                               ("kept.example", False, "kept only"), ("paused.example", False, "paused only")):
        db.add(RankedKeyword(brand_id=brand.id, provider_key="p", host=host, is_own=own, keyword=keyword, position=3,
                             observed_on=today))
    db.flush()

    def report():
        return (set(D.visibility_trend(db, brand.id)["current"]["competitors"]),
                set(D.visibility_by_prompt(db, brand.id, run)[0]["competitors"]),
                {c.name for c in D.competitors(db, brand.id)}, _keyword_gap(db, brand.id)["competitor_keywords"])

    assert report() == ({"Kept", "Paused"}, {"Kept", "Paused"}, {"Kept", "Paused"}, 3)
    update_competitor(paused.id, CompetitorUpdate(is_active=False), brand, db)
    assert report() == ({"Kept"}, {"Kept"}, {"Kept"}, 2)
    assert D.disabled_competitor_hosts(db, brand.id) == {"paused.example"}
    # The competitor list keeps the last figures on record, including after a newer run that did not look for it.
    last = {"rate": 1.0, "previous": None, "observed_at": obs.observed_at.isoformat()}
    assert D.disabled_competitor_visibility(db, brand.id) == {"Paused": last}
    db.add(AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=uuid.uuid4(), provider_key="openai",
                               model="m", language="en", country="US", sample_index=0,
                               observed_at=obs.observed_at + timedelta(days=1), brand_mentioned=False,
                               own_domain_cited=False, answer_text="answer"))
    db.flush()
    assert D.disabled_competitor_visibility(db, brand.id) == {"Paused": last}
    # Still known, so discovery does not suggest it again.
    names, hosts = existing_keys(db, brand)
    assert "paused" in names and any("paused" in host for host in hosts)
    # An edit that does not mention the switch leaves it alone.
    update_competitor(paused.id, CompetitorUpdate(notes="n"), brand, db)
    assert not paused.is_active
    update_competitor(paused.id, CompetitorUpdate(is_active=True), brand, db)
    assert report() == ({"Kept", "Paused"}, {"Kept", "Paused"}, {"Kept", "Paused"}, 3)


def test_own_website_is_removed_from_aliases(workspace):
    db, brand = workspace
    path = Path(__file__).parents[1] / "alembic/versions/b2d8f03a6e41_competitor_alias_hosts.py"
    spec = importlib.util.spec_from_file_location("alias_hosts", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    found = Competitor(brand_id=brand.id, name="Found", aliases=["Found Inc", "Found.example", "other.example", "FND"])
    plain = Competitor(brand_id=brand.id, name="Plain", aliases=["found.example"])
    db.add_all([found, plain])
    db.flush()
    db.add(Domain(brand_id=brand.id, hostname="www.found.example", base_url="https://www.found.example/",
                  role="competitor", competitor_id=found.id))
    db.flush()
    db.execute(text(migration.CLEANUP))
    db.refresh(found)
    db.refresh(plain)
    assert found.aliases == ["Found Inc", "other.example", "FND"]
    assert plain.aliases == ["found.example"]
