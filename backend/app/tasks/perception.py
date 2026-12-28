"""Read sampled AI answers with the writing model for sentiment, credited qualities and objections."""
from __future__ import annotations

from typing import Any

from app.models import Brand
from app.services import answer_perception as P
from app.tasks.context import TaskContext
from app.tasks.registry import task


@task("analyze_ai_answers", "Read sampled AI answers for sentiment, attributes and objections")
def analyze_ai_answers(ctx: TaskContext) -> dict[str, Any]:
    brand = ctx.db.get(Brand, ctx.brand_id)
    if brand is None:
        raise ValueError("Brand not found")
    limit = max(1, min(int(ctx.params.get("limit") or 200), 400))
    return P.analyze(ctx.db, brand, job_id=ctx.job.id, limit=limit, progress=ctx.progress)
