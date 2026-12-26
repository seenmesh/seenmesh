"""Common codes are independent of a brand's creation order and installation."""
import ast
import inspect
import os
from uuid import uuid4

import pytest

from app.core.db import session_scope
from app.intelligence import playbook, strategy
from app.intelligence.brand_chat import ChatReports
from app.intelligence.plan_catalog import CUSTOM_CODES, TASKS, plan_code
from app.models import Brand, PlanItem


def test_catalog_covers_built_in_drafts():
    codes = [code for code, _ in TASKS.values()]
    assert len(codes) == len(set(codes))
    assert all(100 <= code < 900 and 0 < len(text) <= 130 for code, text in TASKS.values())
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
    assert {code // 100 for code, _ in TASKS.values()} == set(range(1, 9))
    assert all((code // 100 == 1) == key.startswith("setup:") for key, (code, _) in TASKS.items())
    assert plan_code("setup:website") == 100
    assert plan_code("business:closed_loop") == 203
    assert plan_code("fix:broken_link") == 309
    assert plan_code("routine:backlinks") == 400
    assert plan_code("fix:social_links") == 500
    assert plan_code("routine:ai_check") == 702
    assert plan_code("fix:tracking") == 802
    assert {plan_code(f"fix:{uuid4()}:missing_title") for _ in range(2)} == {601}
    assert {plan_code(f"manual:{uuid4()}") for _ in range(201)} == {900}
    assert plan_code("ai:custom") == 901
    assert plan_code("legacy-action:old") == 902
    assert not set(CUSTOM_CODES.values()).intersection(value[0] for value in TASKS.values())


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
        assert len(reports.tool_search_brand_records("plan", "6xx")["matches"]) == 2
        for code, expected in ((203, 1), (601, 2), (900, 1), (901, 0), (3, 0)):
            matches = reports.tool_search_brand_records("plan", f"#{code}")["matches"]
            assert len(matches) == expected and all(row["code"] == code for row in matches)
