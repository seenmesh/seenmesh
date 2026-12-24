"""Expire raw payloads while keeping observations, provenance and usage history."""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.tenancy import active_worker_org, verify_shared_database, worker_organization, workspace_ids

# store_bytes can give several records the same path within a second. Every
# reference must have expired. Keep ties in the two most recent observation times.
_EXPIRED = text("""
    WITH snapshots AS (
        SELECT artifact_id, brand_id, url,
               dense_rank() OVER (PARTITION BY brand_id, url ORDER BY observed_at DESC) AS recency
        FROM competitor_observations
        WHERE artifact_id IS NOT NULL
    )
    SELECT a.storage_path, array_agg(a.id) AS ids, min(a.kind) AS kind,
           min(coalesce(a.brand_id::text, 'global')) AS brand,
           min(a.sha256) AS digest, min(a.size_bytes) AS size
    FROM raw_artifacts a
    LEFT JOIN brands b ON b.id = a.brand_id
    LEFT JOIN collection_jobs j ON j.id = a.job_id
    LEFT JOIN snapshots s ON s.artifact_id = a.id
    WHERE NOT (a.meta ? 'payload_deleted_at')
    GROUP BY a.storage_path
    HAVING count(DISTINCT (a.brand_id, a.kind, a.sha256, a.size_bytes)) = 1
       AND bool_and(
           (a.brand_id IS NULL OR (b.id IS NOT NULL AND b.deleted_at IS NULL))
           AND (a.job_id IS NULL OR j.status IN ('succeeded', 'failed', 'cancelled')) IS TRUE
           AND CASE
               WHEN a.kind IN ('ga4_runreport', 'searchanalytics') THEN a.created_at < :reports
               WHEN a.kind = 'crawl' THEN a.created_at < :crawls
               WHEN a.kind IN ('ai_answer', 'brand_mentions') THEN a.created_at < :answers
               WHEN a.kind = 'watched_page' THEN
                   (s.recency > 2 AND s.brand_id = a.brand_id AND s.url = a.meta->>'url'
                    AND a.created_at < :settled) IS TRUE
               ELSE false
           END
       )
""")


def _expire_file(root: Path, row, *, apply: bool) -> bool:
    """Only handle files with the exact layout written by store_bytes."""
    if not re.fullmatch(r"[0-9a-f]{64}", row.digest):
        raise ValueError("Unexpected artifact digest")
    ext = "html" if row.kind == "watched_page" else "json"
    pattern = (rf"{row.brand}/{row.kind}/[0-9]{{4}}/[0-9]{{2}}/[0-9]{{2}}/"
               rf"[0-9]{{6}}-{row.digest[:12]}\.{ext}")
    if not re.fullmatch(pattern, row.storage_path):
        raise ValueError("Unexpected artifact path")

    # Stay inside this workspace even if a directory is replaced by a symlink.
    *directories, name = row.storage_path.split("/")
    with ExitStack() as stack:
        parent = None
        for directory in (root, *directories):
            parent = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            # Recover after unlink but before commit. A missing parent above
            # could mean an unavailable mount, so always retry that case.
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_size != row.size:
            raise ValueError("Unexpected artifact file or size")
        if apply:
            os.unlink(name, dir_fd=parent)
        return True


def cleanup_artifacts(db: Session, *, apply: bool = False, now: datetime | None = None) -> dict:
    """Preview or apply retention in the current workspace and caller's transaction."""
    settings = get_settings()
    root = Path(settings.artifacts_dir)
    org = active_worker_org()
    if settings.shared_cloud:
        if org is None or db.scalar(text("SELECT seenmesh_tenant()")) != org:
            raise RuntimeError("Artifact cleanup requires a matching workspace")
        root /= str(org)
    result = {"files": 0, "bytes": 0, "missing": 0, "errors": 0, "by_kind": {}, "locked": False}
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                     {"key": f"artifact_retention:{org}"}):
        result["locked"] = True
        return result

    now = now or datetime.now(UTC)
    # Give concurrent same-second watched-page writes time to commit.
    cutoffs = {"reports": now - timedelta(days=7), "crawls": now - timedelta(days=30),
               "answers": now - timedelta(days=90), "settled": now - timedelta(minutes=5)}
    rows = db.execute(_EXPIRED, cutoffs, execution_options={"yield_per": 500})
    for batch in rows.partitions(500):
        expired_ids = []
        for row in batch:
            try:
                found = _expire_file(root, row, apply=apply)
            except (OSError, ValueError):
                result["errors"] += 1
                continue
            if found:
                result["files"] += 1
                result["bytes"] += row.size
                result["by_kind"][row.kind] = result["by_kind"].get(row.kind, 0) + 1
            else:
                result["missing"] += 1
            expired_ids.extend(row.ids)
        if apply and expired_ids:
            db.execute(text("""
                UPDATE raw_artifacts
                SET meta = meta || jsonb_build_object('payload_deleted_at', CAST(:stamp AS timestamptz))
                WHERE id = ANY(:ids)
            """), {"ids": expired_ids, "stamp": now})
    return result


def run_retention(*, apply: bool) -> dict:
    with session_scope() as db:
        return cleanup_artifacts(db, apply=apply)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Delete expired files. Default is a read-only preview.")
    args = parser.parse_args()
    verify_shared_database()
    failed = False
    for org in workspace_ids():
        with worker_organization(org):
            result = run_retention(apply=args.apply)
        print(json.dumps({"workspace": str(org) if org else "local", "apply": args.apply, **result}))
        if result["errors"] or result["locked"]:
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
