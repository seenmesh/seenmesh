"""Template page sets come from repeating patterns in stored keywords and searches. No network or model calls."""
import uuid
from types import SimpleNamespace

from app.intelligence import strategy
from app.intelligence.plan_catalog import CODE_ALIASES, TASKS, plan_code
from app.intelligence.strategy import find_page_sets, page_set_items


def test_a_connector_pattern_groups_searches_that_differ_in_one_part():
    sets = find_page_sets([("AI visibility tool for agencies", 40), ("ai visibility tool for publishers", None),
                           ("ai visibility tool for ecommerce", 5), ("ai visibility pricing", 90)])
    assert sets == [{"pattern": "ai visibility tool for [audience]", "url_pattern": "/ai-visibility-tool/for-[audience]",
                     "count": 3, "keywords": [
                         {"keyword": "ai visibility tool for agencies", "impressions": 40, "covered_by": None},
                         {"keyword": "ai visibility tool for ecommerce", "impressions": 5, "covered_by": None},
                         {"keyword": "ai visibility tool for publishers", "impressions": None, "covered_by": None}]}]


def test_a_fixed_ending_groups_searches_and_folds_plurals_and_case():
    sets = find_page_sets([("python interview questions", 10), ("Python Interview Question", 30), ("java interview questions", 5),
                           ("sql interview questions", 1), ("rust interview questions", None)])
    assert [(s["pattern"], s["url_pattern"], s["count"]) for s in sets] == [
        ("[topic] interview questions", "/interview-questions/[topic]", 4)]
    assert sets[0]["keywords"][0] == {"keyword": "python interview question", "impressions": 30, "covered_by": None}


def test_fewer_than_three_distinct_members_is_not_a_set():
    assert find_page_sets([("crm for dentists", 9), ("crm for lawyers", 9), ("crm for dentist", 1)]) == []
    assert find_page_sets([("crm for dentists", 9), ("crm for lawyers", 9), ("crm for plumbers", 1)])[0]["count"] == 3


def test_a_wording_that_adds_or_drops_words_joins_the_set_and_a_swapped_word_does_not():
    same = [("ai search visibility for ecommerce", None), ("ai search visibility for publishers", None),
            ("ai search for local businesses", None), ("best ai search visibility for banks", None)]
    other = [("ai visibility tool for agencies", None), ("ai search monitoring for pr", None), ("ai overviews for branded searches", None),
             ("crm for dentists", None), ("erp for dentists", None)]
    sets = find_page_sets(same + other)
    assert [(s["pattern"], s["url_pattern"], s["count"]) for s in sets] == [
        ("ai search visibility for [audience]", "/ai-search-visibility/for-[audience]", 4)]
    assert sorted(k["keyword"] for k in sets[0]["keywords"]) == sorted(text for text, _ in same)
    # A swapped word is a different product, however many other words match.
    assert find_page_sets([("email marketing software for nonprofits", None), ("email hosting software for startups", None),
                           ("email verification software for agencies", None)]) == []
    assert find_page_sets([("best running shoes for women", None), ("best trail shoes for men", None), ("best hiking shoes for kids", None)]) == []
    # One shared word, or a different connector, is not the same page type. An audience is listed once.
    assert find_page_sets([("tracking for agencies", None), ("rank tracking for startups", None), ("site tracking for shops", None)]) == []
    assert find_page_sets([("ai search visibility for shops", None), ("ai search in europe", None), ("ai search with alerts", None)]) == []
    twice = find_page_sets([("ai search visibility for shops", 9), ("ai search for shops", 1), ("ai search visibility for banks", 1),
                            ("ai search visibility for schools", 1)])
    assert twice[0]["count"] == 3 and "ai search for shops" not in [k["keyword"] for k in twice[0]["keywords"]]


def test_comparison_and_brand_searches_are_left_to_other_tasks():
    assert find_page_sets([("acme vs zoho", 9), ("acme vs hubspot", 9), ("acme vs pipedrive", 9),
                           ("zoho alternatives", 5), ("hubspot alternatives", 5), ("pipedrive alternatives", 5),
                           ("salesforce alternatives", 5), ("monday alternatives", 5)]) == []
    named = [("acme crm for dentists", 9), ("acme crm for lawyers", 9), ("acme crm for plumbers", 9),
             ("ac me pricing template", 1), ("zoho pricing template", 1)]
    assert find_page_sets(named, skip=["Acme", "Ac Me", "Zoho"]) == []
    assert find_page_sets(named)[0]["pattern"] == "acme crm for [audience]"


def test_one_fixed_word_needs_a_known_page_type_and_five_members():
    tools = [(f"{name} testing", 5) for name in ("unit", "load", "smoke", "stress", "mobile", "api")]
    assert find_page_sets(tools) == []
    templates = [(f"{name} template", 5) for name in ("invoice", "resume", "proposal", "budget")]
    assert find_page_sets(templates) == []
    assert find_page_sets([*templates, ("roadmap template", None)])[0]["pattern"] == "[topic] template"


def test_question_stems_years_and_double_slots_are_not_templates():
    assert find_page_sets([("how to track ai citations", 9), ("how to track rankings", 9), ("how to track backlinks", 9),
                           ("seo trends 2024", 9), ("seo trends 2025", 9), ("seo trends 2026", 9),
                           ("jobs for nurses in london", 9), ("jobs for teachers in paris", 9), ("jobs for chefs in rome", 9)]) == []


def test_the_longer_pattern_wins_when_members_share_the_next_word():
    rows = [(f"{role} interview questions", 5) for role in ("python", "java", "sql", "rust", "nurse")]
    patterns = [s["pattern"] for s in find_page_sets(rows)]
    assert patterns == ["[topic] interview questions"]      # not "[topic] questions"


def test_covered_searches_are_marked_and_listed_after_open_ones():
    rows = [("crm for dentists", 50, "/dentists"), ("crm for lawyers", 20), ("crm for plumbers", 10), ("crm for gyms", None),
            ("crm for vets", 3)]
    pages = [("/industries/gyms", "the best crm for gyms and studios acme"), ("/blog", "crm for plumbing and crm for vetsure")]
    found, = find_page_sets(rows, pages)
    assert found["count"] == 5
    assert [(k["keyword"], k["impressions"], k["covered_by"]) for k in found["keywords"]] == [
        ("crm for lawyers", 20, None), ("crm for plumbers", 10, None), ("crm for vets", 3, None),
        ("crm for dentists", 50, "/dentists"), ("crm for gyms", None, "/industries/gyms")]


def test_a_mostly_covered_set_is_dropped():
    rows = [("crm for dentists", 50, "/dentists"), ("crm for lawyers", 20, "/lawyers"), ("crm for plumbers", 10), ("crm for gyms", 1)]
    assert find_page_sets(rows) == []


def test_sets_are_ordered_by_size_then_demand_and_capped():
    rows = []
    for n, head in enumerate(("crm", "erp", "cms", "lms", "pos", "hris", "ats")):
        for letter in "abcd"[: 4 if head == "erp" else 3]:
            rows.append((f"{head} software for trade{n}{letter}", 10 * n))
    sets = find_page_sets(rows)
    assert len(sets) == 5
    assert sets[0]["pattern"] == "erp software for [audience]" and sets[0]["count"] == 4
    assert [s["pattern"].split()[0] for s in sets[1:]] == ["ats", "hris", "pos", "lms"]
    many, = find_page_sets([(f"crm for city{letter}", 1) for letter in "abcdefghijklmnopqrst"], shown=12)
    assert many["count"] == 20 and len(many["keywords"]) == 12


def brand():
    return SimpleNamespace(id=uuid.uuid4(), brand_name="Acme", brand_aliases=["Acme CRM"])


def stub(monkeypatch, *, queries=(), keywords=(), pages=(), domains=True, competitors=()):
    domain = SimpleNamespace(id=uuid.uuid4())
    run = SimpleNamespace(id=uuid.uuid4())
    monkeypatch.setattr(strategy.D, "primary_domains", lambda db, brand_id: [domain] if domains else [])
    monkeypatch.setattr(strategy.D, "gsc_query_page_rows", lambda db, domain_id, days, minimum, limit: [
        {"query": q, "page": page, "impressions": seen, "position": position} for q, page, seen, position in queries])
    monkeypatch.setattr(strategy.D, "latest_crawl_run", lambda db, domain_id: run if pages else None)
    monkeypatch.setattr(strategy.D, "html_pages", lambda db, run_id: [
        SimpleNamespace(path=path, title=title, h1=None) for path, title in pages])
    monkeypatch.setattr(strategy.D, "competitors", lambda db, brand_id: [SimpleNamespace(name=n) for n in competitors])
    return SimpleNamespace(scalars=lambda statement: list(keywords))


def test_the_task_exists_only_when_a_pattern_qualifies(monkeypatch):
    db = stub(monkeypatch, keywords=["crm for dentists", "crm for lawyers", "crm pricing"])
    assert page_set_items(db, brand()) == []
    assert page_set_items(stub(monkeypatch, keywords=["crm for dentists"] * 3, domains=False), brand()) == []
    db = stub(monkeypatch, keywords=["crm for dentists", "crm for lawyers", "crm for plumbers"])
    task, = page_set_items(db, brand())
    assert (task.key, task.section, task.category, task.cadence, task.origin) == ("strategy:page_sets", "strategy", "content", "once", "rule")
    assert task.title == "1 repeating search pattern could share a page template"
    assert task.confidence == .4 and task.evidence[0]["measurement_type"] == "declared"
    assert task.suggestions["page_sets"][0]["pattern"] == "crm for [audience]"
    assert task.suggestions["success_criteria"] and task.suggestions["measurement"]
    assert task.target_keywords == ["crm for dentists", "crm for lawyers", "crm for plumbers"]
    guard = " ".join(task.steps)
    assert "A swapped word is not enough" in guard and "3–5 pages first" in guard and "near-duplicates" in guard


def test_search_console_adds_demand_and_marks_searches_a_page_already_ranks_for(monkeypatch):
    db = stub(monkeypatch, keywords=["crm for gyms", "Acme CRM for dentists", "zoho for dentists"], competitors=["Zoho"], queries=[
        ("crm for dentists", "https://acme.test/dentists", 300, 4.2), ("crm for dentists", "https://acme.test/", 20, 40.0),
        ("crm for lawyers", "https://acme.test/", 80, 55.0), ("crm for plumbers", "https://acme.test/blog/trades", 9, 31.0),
        ("crm for vets", "https://acme.test/", 5, 60.0),
    ], pages=[("/gyms", "CRM for gyms | Acme")])
    task, = page_set_items(db, brand())
    found, = task.suggestions["page_sets"]
    assert found["count"] == 5 and found["keywords"] == [
        {"keyword": "crm for lawyers", "impressions": 80, "covered_by": None},
        {"keyword": "crm for plumbers", "impressions": 9, "covered_by": None},
        {"keyword": "crm for vets", "impressions": 5, "covered_by": None},
        {"keyword": "crm for dentists", "impressions": 320, "covered_by": "/dentists"},
        {"keyword": "crm for gyms", "impressions": None, "covered_by": "/gyms"}]
    assert task.confidence == .6 and task.evidence[0]["table"] == "search_observations"
    assert task.target_keywords == ["crm for lawyers", "crm for plumbers", "crm for vets"]


def test_the_task_joins_the_other_strategy_proposals(monkeypatch):
    db = stub(monkeypatch, keywords=["crm for dentists", "crm for lawyers", "crm for plumbers"])
    monkeypatch.setattr(strategy, "strategy_context", lambda db, brand: {"domains": []})
    assert [d.key for d in strategy.strategy_items(db, brand())] == ["strategy:page_sets"]


def test_catalog_entry_uses_a_new_code_and_leaves_the_retired_one_alone():
    assert plan_code("strategy:page_sets") == 623 and 623 not in CODE_ALIASES
    assert CODE_ALIASES[620] == 327
    assert TASKS["strategy:page_sets"].title == "Create pages for repeated search patterns"
