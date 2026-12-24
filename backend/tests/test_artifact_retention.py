from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from app.core.artifacts import store_json
from app.core.config import get_settings
from app.core.tenancy import worker_organization
from app.services.artifact_retention import _expire_file, cleanup_artifacts


@pytest.mark.parametrize("problem", ["path", "digest", "size", "link", "directory_link", "missing_directory"])
def test_cleanup_rejects_unsafe_files(tmp_path, monkeypatch, problem):
    monkeypatch.setattr(get_settings(), "artifacts_dir", str(tmp_path))
    brand = uuid4()
    path, digest, size = store_json(brand, "crawl", {"test": True})
    row = SimpleNamespace(brand=str(brand), kind="crawl", storage_path=path, digest=digest, size=size)
    original = tmp_path / path
    if problem == "path":
        row.storage_path = "../" + tmp_path.name + "/" + path
    elif problem == "digest":
        row.digest = "../" + digest[3:]
    elif problem == "size":
        row.size += 1
    elif problem == "link":
        target = original.rename(tmp_path / "target")
        original.symlink_to(target)
    else:
        directory = original.parent
        moved = directory.rename(tmp_path / "other")
        if problem == "directory_link":
            directory.symlink_to(moved, target_is_directory=True)
        original = moved / original.name

    with pytest.raises((ValueError, OSError)):
        _expire_file(tmp_path, row, apply=True)
    assert original.is_file()


def test_cloud_cleanup_requires_matching_workspace(monkeypatch):
    monkeypatch.setattr(get_settings(), "shared_cloud", True)
    db = Mock()
    db.scalar.return_value = uuid4()
    for org in (None, uuid4()):
        with worker_organization(org), pytest.raises(RuntimeError, match="workspace"):
            cleanup_artifacts(db, apply=True)
    db.execute.assert_not_called()


@pytest.mark.parametrize("queue", ["default", "", "crawler"])
def test_only_general_worker_schedules_daily_retention(monkeypatch, queue):
    from worker import main

    monkeypatch.setattr(main.settings, "worker_queue", queue)
    with patch.object(main.BackgroundScheduler, "start"), patch.object(main.threading.Thread, "start"):
        job = main.start_scheduler().get_job("artifact_retention")
    if queue == "crawler":
        assert job is None
        return
    assert job.func is main.for_each_workspace and job.args == (main.expire_artifacts,)
    today = datetime(2026, 1, 1, 0, 30, tzinfo=UTC)
    assert job.trigger.get_next_fire_time(today, today) == datetime(2026, 1, 2, 0, 30, tzinfo=UTC)
    with patch.object(main, "run_retention", return_value={"missing": 0, "errors": 0}) as run:
        main.expire_artifacts()
    run.assert_called_once_with(apply=True)
