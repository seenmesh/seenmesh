"""Execution context handed to every task: DB session, queue handle, job row, logging & progress helpers."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.artifacts import store_bytes
from app.models import CollectionJob, RawArtifact
from app.queue.base import TaskQueue
from app.services.policy import reserve


class JobCancelled(Exception):
    pass


@dataclass
class TaskContext:
    db: Session
    queue: TaskQueue
    job: CollectionJob

    @property
    def brand_id(self) -> uuid.UUID | None:
        return self.job.brand_id

    @property
    def params(self) -> dict[str, Any]:
        return self.job.params or {}

    def log(self, message: str, level: str = "info") -> None:
        self.queue.log(self.db, self.job.id, message, level)
        self.db.commit()

    def progress(self, pct: int, message: str | None = None) -> None:
        """Updates progress + heartbeat; raises JobCancelled if cancellation was requested."""
        if not self.queue.heartbeat(self.db, self.job.id, pct, message):
            raise JobCancelled()

    def save_artifact(self, provider_key: str, kind: str, payload: Any, *, content_type: str = "application/json",
                      meta: dict[str, Any] | None = None, ext: str | None = None) -> RawArtifact:
        pid = self.brand_id or "global"
        binary = isinstance(payload, bytes)
        data = payload if binary else json.dumps(payload, ensure_ascii=False, default=str).encode()
        with reserve(self.db, "storage_bytes", len(data), brand_id=self.brand_id, job_id=self.job.id, operation=kind):
            path, sha, size = store_bytes(pid, kind, data, (ext or "bin") if binary else "json")
        art = RawArtifact(brand_id=self.brand_id, job_id=self.job.id, provider_key=provider_key, kind=kind,
                          storage_path=path, content_type=content_type, sha256=sha, size_bytes=size, meta=meta or {})
        self.db.add(art)
        self.db.flush()
        return art
