"""Common codes are independent of a brand's creation order and installation."""
import ast
import inspect
import os
from uuid import uuid4

import pytest

from app.core.db import session_scope
from app.intelligence import playbook, strategy
from app.intelligence.brand_chat import ChatReports
from app.intelligence.plan_catalog import CUSTOM_START, TASKS, plan_code
from app.models import Brand, PlanItem


def test_catalog_covers_built_in_drafts():
    codes = [code for code, _ in TASKS.values()]
    assert len(codes) == len(set(codes))
    assert all(10000 <= code < CUSTOM_START and 0 < len(text) <= 130 for code, text in TASKS.values())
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
    assert {plan_code("business:closed_loop", n) for n in (None, 1, 3, 19, 32)} == {10003}
    assert {plan_code(f"fix:{uuid4()}:missing_title", n) for n in (2, 19)} == {30001}
    assert plan_code("manual:closed_loop", 1) == 90000
    assert plan_code("ai:custom", 42) == 90041
    assert plan_code("legacy-action:old", 2) == 90001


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
        for code, expected in ((10003, 1), (30001, 2), (90000, 1), (90001, 0), (3, 0)):
            matches = reports.tool_search_brand_records("plan", f"#{code}")["matches"]
            assert len(matches) == expected and all(row["code"] == code for row in matches)
