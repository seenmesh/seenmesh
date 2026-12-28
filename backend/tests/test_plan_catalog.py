"""Common codes are independent of a brand's creation order and installation."""
import ast
import inspect
import os
from uuid import uuid4

import pytest

from app.api.routes.plan import _out
from app.core.db import session_scope
from app.intelligence import playbook, strategy
from app.intelligence.brand_chat import ChatReports
from app.intelligence.plan_catalog import CODE_ALIASES, CUSTOM_CODES, TASKS, plan_code
from app.models import Brand, PlanItem


def test_catalog_covers_built_in_drafts():
    codes = [task.code for task in TASKS.values()]
    assert len(codes) == len(set(codes))
    assert not set(codes).intersection(CODE_ALIASES)
    assert len(CODE_ALIASES) == sum(task.previous_code is not None for task in TASKS.values())
    for task in TASKS.values():
        assert 100 <= task.code < 900
        assert 0 < len(task.title) <= 48
        assert 0 < len(task.summary) <= 85
        if task.code not in (203, 204, 206):
            assert 1 <= len(task.steps) <= 3
            assert all(0 < len(step) <= 80 for step in task.steps)
    keys = {playbook.JOURNEY_KEY, *(f"fix:{k}" for k in (*playbook.FIX_RULES, *playbook.SITE_RULES))}
    for module in (playbook, strategy):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", None) != "Draft" or not node.args:
                continue
            key = node.args[0]
            if isinstance(key, ast.Constant):
                keys.add(key.value)
            elif isinstance(key, ast.JoinedStr) and isinstance(key.values[-1], ast.Constant):
                keys.add("fix" + key.values[-1].value)
    assert not keys.difference(TASKS)


def test_codes_are_stable_and_separate_from_custom_tasks():
    assert {task.code // 100 for task in TASKS.values()} == set(range(1, 9))
    assert all((task.code // 100 == 1) == key.startswith("setup:") for key, task in TASKS.items())
    assert plan_code("setup:website") == 100
    assert plan_code("business:closed_loop") == 203
    assert plan_code("fix:broken_link") == 309
    assert plan_code("routine:backlinks") == 400
    assert plan_code("fix:social_links") == 500
    assert plan_code("routine:ai_check") == 702
    assert plan_code("fix:tracking") == 802
    assert plan_code("setup:marketing_profile") == 108
    assert plan_code("strategy:launch") == 808
    assert {plan_code(f"fix:{uuid4()}:missing_title") for _ in range(2)} == {316}
    assert {plan_code(f"manual:{uuid4()}") for _ in range(201)} == {900}
    assert plan_code("ai:custom") == 901
    assert plan_code("legacy-action:old") == 902
    assert not set(CUSTOM_CODES.values()).intersection(value.code for value in TASKS.values())


def test_technical_seo_moves_to_website_without_reusing_retired_codes():
    assert CODE_ALIASES == {**dict(zip(range(601, 612), range(316, 327))), 620: 327}
    assert plan_code(f"fix:{uuid4()}:structured_data") == 324
    assert plan_code("business:logo_schema") == 325
    assert plan_code("strategy:discovery") == 327
    assert plan_code("fix:comparison_pages") == 615
    assert plan_code("strategy:content_hub") == 619
    assert plan_code("routine:article") == 621


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_code_search_includes_all_matching_domains_only_for_this_brand():
    with session_scope() as db:
        for _ in range(2):
            brand = Brand(name="Test", slug=str(uuid4()), brand_name="Test")
            db.add(brand)
            db.flush()
            for n, key in enumerate(("manual:example", "business:closed_loop", f"fix:{uuid4()}:missing_title",
                                     f"fix:{uuid4()}:missing_title"), 1):
                db.add(PlanItem(brand_id=brand.id, key=key, seq=n, section="fix", category="website",
                                source="test", title=key, why="Test"))
        db.flush()
        reports = ChatReports(db, brand)
        assert len(reports.tool_search_brand_records("plan", "3xx")["matches"]) == 2
        assert not reports.tool_search_brand_records("plan", "6xx")["matches"]
        old = reports.tool_search_brand_records("plan", "#601")["matches"]
        assert len(old) == 2 and all(row["code"] == 316 for row in old)
        for code, expected in ((203, 1), (316, 2), (900, 1), (901, 0), (3, 0)):
            matches = reports.tool_search_brand_records("plan", f"#{code}")["matches"]
            assert len(matches) == expected and all(row["code"] == code for row in matches)


def test_concise_copy_applies_to_old_and_new_rules_without_changing_source_material():
    original = "Add a way to capture emails from visitors who are not ready to buy"
    for title in (original, "A newly generated title"):
        row = PlanItem(id=uuid4(), key="business:email_capture", title=title, why="Full background",
                       section="business", category="business", source="business:capture", origin="rule",
                       cadence="once", status="todo", steps=["Original guidance"], suggestions={"page": "https://site.test"})
        item = _out(row)
        assert item["code"] == 207 and item["title"] == "Add an email signup form"
        assert len(item["quick_steps"]) == 2 and item["suggestions"] == row.suggestions
        assert item["original_title"] == row.title == title
        assert item["steps"] == ["Original guidance"] and item["why"] == "Full background"
        for origin in ("ai", "user"):
            row.origin = origin
            custom = _out(row)
            assert custom["title"] == title and custom["summary"] is None and custom["quick_steps"] is None
