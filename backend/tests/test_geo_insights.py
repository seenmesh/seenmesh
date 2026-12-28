"""Source types, assistant searches, branded prompts, demand scores and the perception pass. No network calls."""
import json
import os
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.adapters.ai.common import search_queries_of
from app.adapters.ai.gemini import GeminiAdapter
from app.adapters.ai.openai import OpenAIAdapter
from app.adapters.base import CollectResult, ProviderError
from app.api.routes import geo
from app.core.db import get_engine
from app.intelligence import data as D
from app.models import (AIAnswerMention, AIAnswerObservation, Base, Brand, Competitor, Domain, Keyword, KeywordMetric,
                        PromptDefinition, RankedKeyword, RawArtifact, SubmissionTarget)
from app.services import answer_perception as P, geo_insights as G
from app.services.policy_jobs import AI_CALL_OPERATIONS, JOB_PARAMS
from app.services.providers import ProviderNotConfigured
from app.tasks.registry import all_tasks, load_all


@pytest.fixture()
def db():
    if os.environ.get("RUN_DB_TESTS") != "1":
        pytest.skip("requires test PostgreSQL")
    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            with Session(bind=connection, expire_on_commit=False, autoflush=False, join_transaction_mode="create_savepoint") as session:
                yield session
        finally:
            transaction.rollback()


@pytest.fixture()
def brand(db):
    brand = Brand(name="Star", brand_name="Star", slug=str(uuid4()), brand_aliases=["StarTrips"])
    db.add(brand)
    db.flush()
    db.add(Domain(brand_id=brand.id, hostname="star.test", base_url="https://star.test"))
    rival = Competitor(brand_id=brand.id, name="Moon", aliases=["moon.test"])
    db.add(rival)
    db.flush()
    db.add(Domain(brand_id=brand.id, hostname="www.moonapp.test", base_url="https://www.moonapp.test", role="competitor",
                  competitor_id=rival.id))
    db.commit()
    return brand


def answer(db, brand, prompt, run, *, provider="openai", citations=(), queries=None, mentioned=False, cited=False,
           grounded=True, text="An answer.", artifact=None, when=None):
    obs = AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=run, provider_key=provider, model="m",
                              language="en", country="US", grounded=grounded, answer_text=text, artifact_id=artifact,
                              citations=[{"url": u, "domain": G._host(u.split("/")[2]), "title": None} for u in citations],
                              search_queries=queries, brand_mentioned=mentioned, own_domain_cited=cited,
                              observed_at=when or datetime.now(UTC))
    db.add(obs)
    db.flush()
    return obs


def prompt(db, brand, text):
    row = PromptDefinition(brand_id=brand.id, text=text)
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------- assistant searches
def test_searches_are_read_from_openai_and_gemini_responses_only():
    openai = {"output": [
        {"type": "web_search_call", "action": {"type": "search", "query": "best trip planner", "queries": ["best trip planner", " family  trip apps "]}},
        {"type": "web_search_call", "action": {"type": "search", "query": "Best Trip Planner"}},
        {"type": "web_search_call", "action": {"type": "open_page", "url": "https://star.test"}},
        {"type": "message", "content": [{"type": "output_text", "text": "Use Star.", "annotations": []}]}]}
    assert search_queries_of("openai", openai) == ["best trip planner", "family trip apps"]
    gemini = {"candidates": [{"groundingMetadata": {"webSearchQueries": ["trip planner reviews", 7, ""]}}]}
    assert search_queries_of("gemini", gemini) == ["trip planner reviews"]
    # A scraped surface returns the finished answer. Related questions are not searches it ran.
    assert search_queries_of("serpapi_ai", {"related_questions": [{"question": "x"}], "search_parameters": {"q": "y"}}) == []
    assert search_queries_of("openai", None) == [] and search_queries_of("openai", {"output": [{"type": "web_search_call"}]}) == []


def test_adapters_carry_the_searches_on_the_answer():
    raw = {"model": "gpt-x", "output": [{"type": "web_search_call", "action": {"queries": ["a b"]}},
                                        {"type": "message", "content": [{"type": "output_text", "text": "Hi", "annotations": []}]}]}
    result = CollectResult(raw=raw, meta={"latency_ms": 1, "request": {"model": "gpt-x", "input": "q"}})
    assert OpenAIAdapter.normalize(SimpleNamespace(key="openai"), result).search_queries == ["a b"]
    raw = {"candidates": [{"content": {"parts": [{"text": "Hi"}]}, "groundingMetadata": {"webSearchQueries": ["c d"]}}]}
    result = CollectResult(raw=raw, meta={"latency_ms": 1, "model": "g", "request": {}})
    assert GeminiAdapter.normalize(SimpleNamespace(key="gemini"), result).search_queries == ["c d"]


def test_fanouts_count_searches_per_answer_and_read_older_answers_from_the_saved_response(db, brand, monkeypatch):
    run = uuid4()
    first, second = prompt(db, brand, "Which trip planner is best?"), prompt(db, brand, "How do I plan a family trip?")
    db.add(Keyword(brand_id=brand.id, text="Best Trip Planner"))
    artifact = RawArtifact(brand_id=brand.id, provider_key="openai", kind="ai_answer", storage_path="a/old.json",
                           content_type="application/json", sha256="0" * 64, size_bytes=2)
    db.add(artifact)
    db.flush()
    answer(db, brand, first, run, queries=["best trip planner", "trip planner reviews"], mentioned=True, cited=True)
    answer(db, brand, second, run, provider="gemini", queries=["Best trip planner"])
    answer(db, brand, second, run, queries=None, artifact=artifact.id)             # stored before the column existed
    answer(db, brand, second, run, provider="serpapi_ai", queries=None, artifact=artifact.id)
    answer(db, brand, first, run, queries=[], grounded=False)
    answer(db, brand, first, uuid4(), queries=["another run"])
    db.commit()
    read = []
    monkeypatch.setattr(G, "read_artifact", lambda path: read.append(path) or json.dumps(
        {"output": [{"type": "web_search_call", "action": {"queries": ["family trip checklist"]}}]}).encode())
    out = G.fanouts(db, brand, run)
    assert read == ["a/old.json"]      # only the OpenAI answer without stored searches is read from disk
    assert (out["answers"], out["answers_with_searches"], out["reporting_answers"]) == (5, 3, 3)
    top = out["queries"][0]
    assert (top["query"], top["answers"], top["providers"], top["tracked"]) == ("best trip planner", 2, ["gemini", "openai"], True)
    assert (top["brand_mentioned"], top["own_domain_cited"], top["prompt_count"]) == (1, 1, 2)
    assert [q["query"] for q in out["queries"][1:]] == ["family trip checklist", "trip planner reviews"]
    assert not out["queries"][1]["tracked"] and out["queries"][1]["prompts"][0]["text"] == "How do I plan a family trip?"

    def unreadable(path):
        raise OSError("gone")
    monkeypatch.setattr(G, "read_artifact", unreadable)
    assert G.fanouts(db, brand, run)["answers_with_searches"] == 2
    assert geo.fanouts(brand, None, db)["run_id"] is not None


# ---------------------------------------------------------------- source types
def test_each_cited_site_gets_the_first_type_that_fits():
    own, rivals, listings = {"star.test"}, {"moon.test", "moonapp.test"}, {"launchlist.test", "techcrunch.com", "wikipedia.org", "bing.com"}
    kind = lambda host, urls=(): G.source_type(host, list(urls), own, rivals, listings)  # noqa: E731
    assert kind("blog.star.test") == "own" and kind("www.moonapp.test") == "competitor"
    assert kind("old.reddit.com") == "community" and kind("community.vendor.test") == "community"
    assert kind("g2.com") == "review" and kind("launchlist.test") == "review"
    # A publisher or reference site keeps its type even when the directory catalog lists it too.
    assert kind("en.wikipedia.org") == "reference" and kind("agency.gov") == "reference" and kind("docs.vendor.test") == "reference"
    assert kind("techcrunch.com") == "media" and kind("docs.launchlist.test") == "review" and kind("bing.com") == "other"
    # A site on no list is blogs and guides only when most of its cited pages are articles.
    assert kind("news.vendor.test") == "blog"
    assert kind("vendor.test", ["https://vendor.test/blog/best-planners", "https://vendor.test/guides/x"]) == "blog"
    assert kind("vendor.test", ["https://vendor.test/pricing", "https://vendor.test/", "https://vendor.test/blog/a"]) == "other"
    assert kind("vendor.test") == "other" and kind("com") == "other"
    assert kind("notreddit.com") == "other"      # a longer name that merely ends the same is another site


def test_sources_report_type_and_share_of_citations(db, brand):
    run, p = uuid4(), prompt(db, brand, "Which trip planner is best?")
    db.add(SubmissionTarget(slug="launchlist", name="Launch List", type="directory", website_url="https://www.launchlist.test/"))
    db.add(SubmissionTarget(slug="sub", name="A subreddit", type="subreddit", website_url="https://forum.vendor.test/"))
    db.add(SubmissionTarget(slug="cite", name="A citation source", type="citation", website_url="https://vendor.test/"))
    answer(db, brand, p, run, citations=["https://star.test/guide", "https://www.moonapp.test/", "https://vendor.test/blog/a",
                                         "https://www.reddit.com/r/travel/1"])
    answer(db, brand, p, run, provider="gemini", citations=["https://moon.test/pricing", "https://www.moonapp.test/", "https://launchlist.test/star",
                                                            "https://vendor.test/blog/b"])
    db.commit()
    out = geo.citations(brand, None, db)
    assert (out["total_answers"], out["total_citations"]) == (2, 8)
    rows = {r["domain"]: r for r in out["domains"]}
    assert {d: r["type"] for d, r in rows.items()} == {
        "star.test": "own", "moonapp.test": "competitor", "moon.test": "competitor", "vendor.test": "blog",
        "reddit.com": "community", "launchlist.test": "review"}
    assert rows["moonapp.test"]["share"] == 0.25 and rows["moonapp.test"]["providers"] == ["gemini", "openai"]
    assert rows["vendor.test"]["type_label"] == "Blogs and guides" and "urls" not in rows["vendor.test"]
    types = {t["type"]: t for t in out["types"]}
    assert list(types) == ["own", "competitor", "blog", "review", "community"]      # empty types are left out
    assert (types["competitor"]["citations"], types["competitor"]["domains"], types["competitor"]["share"]) == (3, 2, 0.375)
    assert round(sum(t["share"] for t in out["types"]), 6) == 1
    assert geo.citations(Brand(id=uuid4(), name="x", brand_name="x", slug="x"), None, db)["domains"] == []


# ---------------------------------------------------------------- branded prompts and demand
def test_a_prompt_is_branded_only_when_it_names_the_brand_or_an_alias():
    brand = Brand(brand_name="Star", brand_aliases=["StarTrips"])
    assert G.is_branded("Is Star good for families?", brand) and G.is_branded("startrips pricing", brand)
    assert not G.is_branded("Which starter plan is best?", brand) and not G.is_branded("", brand)
    assert not G.is_branded("Star", Brand(brand_name="", brand_aliases=[]))


def test_demand_score_steps():
    assert [G.demand_score(v) for v in (0, 49, 50, 199, 200, 999, 1000, 9999, 10000, 500000)] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]


def test_demand_uses_the_closest_keyword_and_stays_empty_when_none_is_close(db, brand, monkeypatch):
    close, far = prompt(db, brand, "Which trip planner is best?"), prompt(db, brand, "How do visas work?")
    tracked = Keyword(brand_id=brand.id, text="Trip Planner")
    db.add(tracked)
    db.flush()
    today = date.today()
    db.add_all([
        KeywordMetric(brand_id=brand.id, keyword_id=tracked.id, provider_key="x", observed_on=today - timedelta(days=30), search_volume=90000),
        KeywordMetric(brand_id=brand.id, keyword_id=tracked.id, provider_key="x", observed_on=today, search_volume=1200),
        RankedKeyword(brand_id=brand.id, provider_key="x", host="star.test", observed_on=today, keyword="trip planner", position=3, search_volume=5),
        RankedKeyword(brand_id=brand.id, provider_key="x", host="moon.test", observed_on=today, keyword="cheap flights", position=3, search_volume=40000),
        RankedKeyword(brand_id=brand.id, provider_key="x", host="moon.test", observed_on=today, keyword="no volume", position=3)])
    db.commit()
    assert G._volumes(db, brand.id) == {"trip planner": 1200, "cheap flights": 40000}      # newest tracked reading wins
    vectors = {"Which trip planner is best?": [1, 0.2, 0], "How do visas work?": [0, 0, 1], "trip planner": [1, 0, 0], "cheap flights": [0, 1, 0.5]}
    monkeypatch.setattr(G.embeddings, "embed_local", lambda texts: [vectors[t] for t in texts])
    assert G.demand(db, brand, [close, far]) == {close.id: {"score": 4, "volume": 1200, "keyword": "trip planner"}}
    monkeypatch.setattr(G.embeddings, "embed_local", lambda texts: None)
    assert G.demand(db, brand, [close]) == {} and G.demand(db, brand, []) == {}
    out = geo.list_prompts(brand, db)
    assert [(p.text, p.branded, p.demand) for p in out] == [(close.text, False, None), (far.text, False, None)]


def test_visibility_reports_branded_and_non_branded_prompts_apart(db, brand):
    run = uuid4()
    named, open_ = prompt(db, brand, "Is StarTrips worth it?"), prompt(db, brand, "Which trip planner is best?")
    answer(db, brand, named, run, mentioned=True)
    answer(db, brand, open_, run, mentioned=True)
    answer(db, brand, open_, run, provider="gemini")
    answer(db, brand, open_, run, provider="gemini")
    db.commit()
    rows = {r["prompt"]: r["branded"] for r in D.visibility_by_prompt(db, brand.id, run)}
    assert rows == {named.text: True, open_.text: False}
    summary = D.visibility_summary(db, brand.id, run)
    assert summary["brand_mention_rate"] == 0.5
    assert summary["branded"] == {"prompts": 1, "samples": 1, "brand_mention_rate": 1.0}
    assert summary["non_branded"] == {"prompts": 1, "samples": 3, "brand_mention_rate": 0.333}
    assert geo.create_prompts([geo.PromptIn(text="Does Star have an app?")], brand, db)[0].branded


# ---------------------------------------------------------------- perception
class Writer:
    config = {"model": "test-model"}

    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def chat(self, messages):
        self.sent.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=reply if isinstance(reply, str) else json.dumps(reply), usage={"prompt_tokens": 9, "completion_tokens": 3})


def use_writer(monkeypatch, replies):
    writer, usage = Writer(replies), []
    monkeypatch.setattr(P, "pick_generator", lambda db, brand_id, provider_key=None: SimpleNamespace(id=None, provider_key="example"))
    monkeypatch.setattr(P, "build_adapter", lambda conn: writer)
    monkeypatch.setattr(P, "record_usage", lambda *a, **k: usage.append(k))
    monkeypatch.setattr(P, "reserve", lambda *a, **k: nullcontext())
    monkeypatch.setattr(P, "check_budget", lambda *a, **k: None)
    return writer, usage


def mention(db, obs, name, kind="competitor", sentiment="neutral", snippet=None):
    # Real mentions are numbered in order of appearance. The brand is first here so the order sent to the model is fixed.
    row = AIAnswerMention(observation_id=obs.id, brand_id=obs.brand_id, entity_type=kind, entity_name=name,
                          position=1 if kind == "brand" else 2,
                          sentiment=sentiment, context_snippet=snippet)
    db.add(row)
    db.flush()
    return row


def test_labels_are_short_lowercase_and_deduplicated():
    assert P._labels(["Easy to use!", "easy to use", "  LOW   price ", "a b c d", "", None, 7], 3, 4) == ["easy to use", "low price", "7"]
    assert P._labels(["one", "two", "three", "four", "five"], 3, 4) == ["one", "two", "three", "four"]
    assert P._labels("not a list", 3, 4) == [] and P._label("x" * 200, 3) == "x" * 60


def test_the_model_pass_stores_sentiment_qualities_and_objections_once(db, brand, monkeypatch):
    run, p = uuid4(), prompt(db, brand, "Which trip planner is best?")
    answers = [answer(db, brand, p, run, text=f"Answer {i}. Star is reliable but pricey. Moon is cheap.", when=datetime.now(UTC) - timedelta(minutes=i))
               for i in range(5)]
    for obs in answers:
        mention(db, obs, "Star", "brand", "negative", "Star is reliable but pricey.")
        mention(db, obs, "Moon")
    silent = answer(db, brand, p, run, text="Nobody named.")
    old = answer(db, brand, p, uuid4(), text="Older run.", when=datetime.now(UTC) - timedelta(days=2))
    mention(db, old, "Star", "brand")
    db.commit()
    assert [o.id for o in P.pending(db, brand)] == [o.id for o in answers] and silent.id not in {o.id for o in P.pending(db, brand)}

    def reply(ids):
        return {"answers": [{"id": i, "companies": [
            {"name": "star", "sentiment": "positive", "attributes": ["Reliable", "reliable", "Very Long Label Here Now"], "objections": ["High price for small teams"]},
            {"name": "Moon", "sentiment": "glowing", "attributes": ["low price"], "objections": []},
            {"name": "Unknown Co", "sentiment": "negative"}]} for i in ids]}
    # The second call skips its only answer and repeats an id that does not exist.
    writer, usage = use_writer(monkeypatch, [reply([1, 2, 3, 4]), {"answers": [{"id": 9, "companies": []}, "junk"]}])
    steps = []
    out = P.analyze(db, brand, job_id=None, limit=50, progress=lambda pct, text: steps.append(pct))
    assert (out["answers_analysed"], out["mentions_updated"], out["calls"], out["remaining"], out["stopped"]) == (4, 8, 2, 1, None)
    assert len(usage) == 2 and usage[0]["operation"] == "answer_perception" and steps[-1] == 95
    sent = json.loads(writer.sent[0][1]["content"])
    assert [a["id"] for a in sent["answers"]] == [1, 2, 3, 4] and sent["answers"][0]["companies"] == ["Star", "Moon"]
    assert "reliable" in json.loads(writer.sent[1][1]["content"])["known_labels"]      # later calls reuse earlier labels
    star = db.query(AIAnswerMention).filter_by(observation_id=answers[0].id, entity_name="Star").one()
    moon = db.query(AIAnswerMention).filter_by(observation_id=answers[0].id, entity_name="Moon").one()
    assert (star.sentiment, star.sentiment_method) == ("positive", "ai")
    assert star.perception == {"attributes": ["reliable"], "objections": ["high price for small teams"]}
    assert (moon.sentiment, moon.sentiment_method, moon.perception) == ("neutral", "ai", {"attributes": ["low price"], "objections": []})
    assert db.get(AIAnswerObservation, answers[0].id).sentiment == "positive"
    left = db.query(AIAnswerMention).filter_by(observation_id=answers[4].id, entity_name="Star").one()
    assert (left.sentiment, left.sentiment_method, left.perception) == ("negative", "lexicon", None)

    summary = P.summary(db, brand, days=28)
    assert (summary["analysed_answers"], summary["pending_answers"], summary["model_ready"]) == (4, 1, True)
    first, second = summary["entities"]
    assert (first["name"], first["type"], first["answers"], first["positive"], first["negative"]) == ("Star", "brand", 4, 4, 0)
    assert first["attributes"] == [{"label": "reliable", "count": 4}]
    assert first["objections"][0]["label"] == "high price for small teams" and first["objections"][0]["count"] == 4
    assert first["objections"][0]["snippet"] == "Star is reliable but pricey." and first["objections"][0]["observation_id"]
    assert (second["name"], second["neutral"], second["objections"]) == ("Moon", 4, [])

    # A second run reads only what is left, and a provider failure after some progress keeps that progress.
    writer, _ = use_writer(monkeypatch, [reply([1])])
    assert P.analyze(db, brand)["answers_analysed"] == 1 and len(writer.sent) == 1
    assert P.analyze(db, brand)["note"].startswith("Every answer") and P.summary(db, brand)["pending_answers"] == 0


def test_the_model_pass_fails_loudly_when_nothing_could_be_read(db, brand, monkeypatch):
    run, p = uuid4(), prompt(db, brand, "Which trip planner is best?")
    for i in range(5):
        mention(db, answer(db, brand, p, run, text=f"Star {i}", when=datetime.now(UTC) - timedelta(minutes=i)), "Star", "brand")
    db.commit()
    use_writer(monkeypatch, [ProviderError("down")])
    with pytest.raises(ProviderError):
        P.analyze(db, brand)
    use_writer(monkeypatch, [{"answers": [{"id": 1, "companies": []}]}, ProviderError("down")])
    out = P.analyze(db, brand)
    assert (out["answers_analysed"], out["calls"], out["stopped"], out["remaining"]) == (1, 1, "down", 4)

    def missing(*a, **k):
        raise ProviderNotConfigured("no model")
    monkeypatch.setattr(P, "pick_generator", missing)
    with pytest.raises(ProviderNotConfigured):
        P.analyze(db, brand)
    assert P.summary(db, brand)["model_ready"] is False


def test_the_perception_job_is_registered_and_allowed_for_managed_workspaces():
    load_all()
    assert "analyze_ai_answers" in all_tasks()
    assert AI_CALL_OPERATIONS["analyze_ai_answers"] == P.AI_OPERATION and JOB_PARAMS["analyze_ai_answers"] == {"limit"}
