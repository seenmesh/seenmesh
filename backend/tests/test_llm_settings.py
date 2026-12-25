"""Exercise the installation settings and worker together, with no outbound calls."""
import os
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.ai.common import AIAnswer
from app.api.routes.llm_settings import ModelChoice, ModelChoices, llm_settings, save_llm_settings
from app.core import account_scope
from app.core.db import get_engine
from app.intelligence.analyst import pick_analyst_connection
from app.intelligence.brand_chat import chat_connection_and_adapter
from app.models import AIAnswerObservation, Brand, PromptDefinition
from app.models.provider import SystemProvider
from app.services.providers import build_adapter
from app.tasks import geo


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires migrated PostgreSQL")
def test_model_choices_round_trip_and_execute_only_selected_models(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "openai_api_key", "test")
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test")
    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                account = db.info["account_id"] = uuid.uuid4()
                # The brand is visible only inside this test's outer transaction.
                # Keep the independent usage checks and their writes in it too.
                monkeypatch.setattr("app.services.policy._independent", lambda source: Session(
                    sql, join_transaction_mode="create_savepoint", info=source.info))
                brand = Brand(account_id=account, name="Test", brand_name="Test", slug=uuid.uuid4().hex)
                conn = SystemProvider(category="ai", provider_key="openai",
                                          display_name="OpenAI", config={"model": "legacy", "use_for_analysis": True})
                chat_conn = SystemProvider(category="ai", provider_key="gemini",
                                               display_name="Gemini", config={}, visibility_models=[])
                db.add_all([brand, conn, chat_conn])
                db.flush()
                db.add(PromptDefinition(brand_id=brand.id, text="Example", samples_per_run=1))
                db.commit()
                original = llm_settings(db)
                assert original["analyst"]["source"] == str(conn.id)
                assert original["visibility"] == [{"source": str(conn.id), "model": "legacy"}]
                assert original["chat"] is None
                assert chat_connection_and_adapter(db, brand)[0].id == conn.id
                choices = ModelChoices(
                    chat=ModelChoice(source=str(chat_conn.id), model="chat-only"),
                    analyst=ModelChoice(source=str(conn.id), model="analysis"),
                    visibility=[{"source": str(conn.id), "model": name, "sampling": {"grounding": search}}
                                for name, search in [("gpt-6-astra", False), ("gpt-6.2-sol", True)]])
                save_llm_settings(choices, db)
                db.expire_all()
                saved = llm_settings(db)
                assert saved["chat"] == choices.chat.model_dump()
                selected, chat_adapter = chat_connection_and_adapter(db, brand)
                assert selected.id == chat_conn.id and chat_adapter.config["analysis_model"] == "chat-only"
                assert saved["analyst"] == choices.analyst.model_dump()
                assert saved["visibility"] == [c.model_dump() for c in choices.visibility]
                adapter_config = build_adapter(pick_analyst_connection(db, brand.id)).config
                assert adapter_config["analysis_model"] == "analysis"
                assert "temperature" not in adapter_config and adapter_config["web_search"] is True
                assert adapter_config["visibility_sampling"] == {
                    "gpt-6-astra": {"grounding": False}, "gpt-6.2-sol": {"grounding": True}}
                # An older client can reorder selections without losing model-specific values.
                save_llm_settings(ModelChoices(analyst=choices.analyst, visibility=[
                    {"source": str(conn.id), "model": name} for name in ("gpt-6.2-sol", "gpt-6-astra")]), db)
                assert llm_settings(db)["visibility"] == saved["visibility"][::-1]
                adapter = MagicMock()
                adapter.collect.side_effect = lambda req: SimpleNamespace(raw=req)
                adapter.normalize.side_effect = lambda res: AIAnswer("Answer", res.raw["model"], None, False, "none", [], {}, 1)
                monkeypatch.setattr(geo, "build_adapter", lambda c: adapter)
                ctx = MagicMock(db=db, brand_id=brand.id, params={"concurrency": 1})
                ctx.job.id = ctx.save_artifact.return_value.id = None
                assert geo.run_ai_visibility(ctx)["samples_saved"] == 2
                assert set(db.scalars(select(AIAnswerObservation.model).where(
                    AIAnswerObservation.brand_id == brand.id))) == {"gpt-6-astra", "gpt-6.2-sol"}
                save_llm_settings(ModelChoices(analyst=choices.analyst, visibility=[]), db)
                assert "visibility_sampling" not in conn.config
                with pytest.raises(geo.ProviderNotConfigured):
                    geo.run_ai_visibility(ctx)
                # SerpApi uses the same prompts and estimates, without a model override.
                from app.services.policy_jobs import estimated_checks
                monkeypatch.setattr(get_settings(), "serpapi_api_key", "fixture")
                services = ["google_ai_mode", "bing_copilot"]
                save_llm_settings(ModelChoices(analyst=choices.analyst, visibility=[
                    ModelChoice(source="serpapi_ai", model=m) for m in services]), db)
                assert estimated_checks(db, brand.id) == 2
                def fake_adapter(c):
                    assert c.provider_key == "serpapi_ai"
                    fake = MagicMock()
                    fake.collect.side_effect = lambda req: SimpleNamespace(raw=req)
                    fake.normalize.side_effect = lambda res: AIAnswer("Answer", c.config["surface"], None, True,
                                                                     "provider_search", [], {}, 1)
                    return fake
                monkeypatch.setattr(geo, "build_adapter", fake_adapter)
                assert geo.run_ai_visibility(ctx)["samples_saved"] == 2
                assert set(db.scalars(select(AIAnswerObservation.model).where(
                    AIAnswerObservation.provider_key == "serpapi_ai"))) == set(services)
                save_llm_settings(ModelChoices(analyst=choices.analyst, visibility=[], manage_serpapi=True), db)
                assert estimated_checks(db, brand.id) == 0
                assert llm_settings(db)["chat"] == choices.chat.model_dump()  # Older clients omit this field.
                save_llm_settings(ModelChoices(analyst=choices.analyst, chat=None, visibility=[]), db)
                selected, chat_adapter = chat_connection_and_adapter(db, brand)
                assert selected.id == conn.id and chat_adapter.config["analysis_model"] == "analysis"
                db.info["account_id"] = uuid.uuid4()
                assert llm_settings(db)["analyst"] == choices.analyst.model_dump()
                assert db.get(Brand, brand.id, populate_existing=True) is None
        finally:
            transaction.rollback()


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires migrated PostgreSQL")
def test_model_catalog_cache_refresh_and_provider_grouping(monkeypatch):
    from app.api.routes import llm_settings as routes
    from app.api.routes.integrations import provider_status
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "openai_api_key", "test")
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test")
    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint") as db:
                account = db.info["account_id"] = uuid.uuid4()
                conn = SystemProvider(category="ai", provider_key="openai",
                                          display_name="OpenAI", config={})
                db.add(conn)
                db.commit()
                source = str(conn.id)
                fetch = MagicMock(side_effect=[[], ["first"], ["second"], ValueError("invalid catalog")])
                monkeypatch.setattr(routes, "list_models", fetch)
                assert routes.model_catalog(source, False, db) == []
                assert routes.model_catalog(source, False, db) == ["first"]
                db.expire_all()
                assert routes.model_catalog(source, False, db) == ["first"]
                assert routes.model_catalog(source, True, db) == ["second"]
                with pytest.raises(HTTPException, match="Could not load models"):
                    routes.model_catalog(source, True, db)
                assert routes.model_catalog(source, False, db) == ["second"]
                assert fetch.call_count == 4
                groups = {row["id"]: row for row in provider_status(db)}
                assert set(groups["Ahrefs"]["provider_keys"]) == {"ahrefs_backlinks", "ahrefs_keywords"}
                assert groups["OpenAI"]["configured"]
                assert "gemini" not in groups["Google"]["provider_keys"]
                db.info["account_id"] = uuid.uuid4()
                assert routes.model_catalog(source, False, db) == ["second"]
                assert fetch.call_count == 4
        finally:
            transaction.rollback()


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires migrated PostgreSQL")
def test_drawer_save_rolls_back_all_changes_on_failure():
    from app.api.routes.integrations import ConfigurationChange, save_configurations

    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint") as db:
                db.info["account_id"] = uuid.uuid4()
                changes = [ConfigurationChange(provider_key="rss", config={"fetch_full_text": False}),
                           ConfigurationChange(provider_key="hackernews", config={"hits_per_query": 5})]
                with pytest.raises(HTTPException):
                    save_configurations([changes[0], ConfigurationChange(provider_key="unknown", config={})], db)
                assert not db.scalars(select(SystemProvider)).all()
                save_configurations(changes, db)
                assert {row.provider_key for row in db.scalars(select(SystemProvider))} == {"rss", "hackernews"}
        finally:
            transaction.rollback()


def test_sampling_choices_round_trip_without_overwriting_models_or_other_config(monkeypatch):
    from app.api.routes import llm_settings as routes
    from app.core.config import get_settings

    account = uuid.uuid4()
    db = MagicMock()
    db.info = {"account_id": account}
    monkeypatch.setattr(get_settings(), "gemini_api_key", "example")
    monkeypatch.setattr(get_settings(), "openai_api_key", "example")
    rows = [SystemProvider(id=uuid.uuid4(), provider_key="gemini", display_name="Google Gemini",
                               config={"model": "existing", "other": True}, is_enabled=True, visibility_models=[])]
    monkeypatch.setattr(routes, "_connections", lambda *args, **kwargs: rows)
    options = {item["provider"]: item for item in llm_settings(db)["options"]}
    gemini = options["gemini"]["id"]
    openai = options["openai"]["id"]
    assert options["gemini"]["sampling"] == {"grounding": True}
    assert "gemini-3.8-flash" in options["gemini"]["search_models"]
    assert "sampling" not in options["openrouter"]
    assert "gpt-6-astra" in options["openai"]["search_models"]
    with pytest.raises(HTTPException, match="grounding"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[
            {"source": openai, "model": "gpt-4.1-nano", "sampling": {"grounding": True}}]), db)
    save_llm_settings(ModelChoices(analyst=None, visibility=[], sampling={
        gemini: {"grounding": False},
        openai: {"grounding": False},
    }), db)
    assert rows[0].config == {"model": "existing", "other": True, "google_search": False}
    saved = next(o for o in llm_settings(db)["options"] if o["id"] == gemini)
    assert saved["sampling"] == {"grounding": False}
    db.add.assert_called_once()
    new = db.add.call_args.args[0]
    assert new.provider_key == "openai" and new.config == {"web_search": False}
    assert new.visibility_models == []


def test_sampling_rejects_credentials_and_unsupported_grounding(monkeypatch):
    from pydantic import ValidationError
    from app.api.routes import llm_settings as routes
    from app.core.config import get_settings

    with pytest.raises(ValidationError):
        ModelChoices(analyst=None, visibility=[], sampling={"x": {"grounding": True, "api_key": "bad"}})
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "example")
    monkeypatch.setattr(routes, "_connections", lambda *args, **kwargs: [])
    db = MagicMock()
    db.info = {"account_id": uuid.uuid4()}
    source = next(o["id"] for o in llm_settings(db)["options"] if o["provider"] == "claude")
    with pytest.raises(HTTPException, match="grounding"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[], sampling={
            source: {"grounding": True}}), db)
    with pytest.raises(HTTPException, match="grounding"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[
            {"source": source, "model": "example", "sampling": {"grounding": True}}]), db)
    for bad in [{"temperature": 1, "grounding": False}, {"grounding": 1}, {"grounding": True, "extra": "unknown"}]:
        with pytest.raises(ValidationError):
            ModelChoices(analyst=None, visibility=[{"source": source, "model": "x", "sampling": bad}])
    db.add.assert_not_called()


def test_serpapi_visibility_catalog_and_duplicate_validation(monkeypatch):
    from app.api.routes import llm_settings as routes
    from app.core.config import get_settings

    db = MagicMock()
    monkeypatch.setattr(routes, "_connections", lambda *args, **kwargs: [])
    monkeypatch.setattr(get_settings(), "serpapi_api_key", "")
    assert not any(o["provider"] == "serpapi_ai" for o in llm_settings(db)["options"])
    choice = ModelChoice(source="serpapi_ai", model="google_ai_mode")
    with pytest.raises(HTTPException, match="unavailable"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[choice]), db)
    monkeypatch.setattr(get_settings(), "serpapi_api_key", "test")
    options = [o for o in llm_settings(db)["options"] if o["provider"] == "serpapi_ai"]
    assert len(options) == 1 and not options[0]["can_analyze"] and "sampling" not in options[0]
    assert list(options[0]["fixed_models"].values()) == [
        "Google AI Overview", "Google AI Mode", "Google Gemini", "Bing Copilot"]
    with pytest.raises(HTTPException, match="sampling"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[
            {**choice.model_dump(), "sampling": {"grounding": True}}]), db)
    bad = ModelChoice(source=choice.source, model="custom")
    for body in [ModelChoices(analyst=None, visibility=[bad]), ModelChoices(analyst=choice, visibility=[]),
                 ModelChoices(analyst=None, chat=choice, visibility=[]),
                 ModelChoices(analyst=None, visibility=[], sampling={choice.source: {"grounding": True}})]:
        with pytest.raises(HTTPException) as exc:
            save_llm_settings(body, db)
        assert exc.value.status_code == 422
    model = ModelChoice(source="new:openai", model="example")
    with pytest.raises(HTTPException, match="once"):
        save_llm_settings(ModelChoices(analyst=None, visibility=[model, model]), db)
    db.add.assert_not_called()
    db.commit.assert_not_called()
