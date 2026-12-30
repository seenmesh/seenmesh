"""Crawler findings our own home page check contradicts are removed, for new crawls and stored ones."""
import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models import AuditFinding, Brand, CrawlRun, Domain, PageSnapshot
from app.tasks.crawl import drop_disproved_findings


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
                domain = Domain(brand_id=brand.id, hostname="test.example", base_url="https://test.example/")
                db.add(domain)
                db.flush()
                yield db, brand, domain
        finally:
            transaction.rollback()


def crawl(db, brand, domain, signals):
    run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone",
                   findings_count={"critical": 1, "warning": 3})
    db.add(run)
    db.flush()
    db.add(PageSnapshot(crawl_run_id=run.id, brand_id=brand.id, domain_id=domain.id, url="https://test.example/",
                        path="/", signals=signals))
    for code, severity in (("site_brotli_support", "warning"), ("site_webp_support", "warning"),
                           ("site_avif_support", "warning"), ("broken_link", "critical")):
        db.add(AuditFinding(crawl_run_id=run.id, brand_id=brand.id, domain_id=domain.id, code=code,
                            category="technical", severity=severity, message=code))
    db.flush()
    return run


def codes(db, run):
    return set(db.scalars(select(AuditFinding.code).where(AuditFinding.crawl_run_id == run.id)))


def test_new_crawl_drops_only_confirmed_false_findings(workspace):
    db, brand, domain = workspace
    run = crawl(db, brand, domain, {"serves_brotli": True, "serves_webp": None, "serves_avif": False})
    assert drop_disproved_findings(db, run.id) == ["warning"]
    assert codes(db, run) == {"site_webp_support", "site_avif_support", "broken_link"}
    unchecked = crawl(db, brand, domain, {})
    assert drop_disproved_findings(db, unchecked.id) == [] and len(codes(db, unchecked)) == 4


def test_stored_crawls_are_cleaned_and_recounted(workspace):
    db, brand, domain = workspace
    path = Path(__file__).parents[1] / "alembic/versions/c5e19a72b804_drop_disproved_findings.py"
    spec = importlib.util.spec_from_file_location("drop_disproved", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    served = crawl(db, brand, domain, {"serves_brotli": True, "serves_webp": True})
    missing = crawl(db, brand, domain, {"serves_brotli": False})
    db.execute(text(migration.DROP_DISPROVED))
    db.refresh(served)
    db.refresh(missing)
    assert codes(db, served) == {"site_avif_support", "broken_link"}
    assert served.findings_count == {"critical": 1, "warning": 1}
    assert len(codes(db, missing)) == 4 and missing.findings_count == {"critical": 1, "warning": 3}
