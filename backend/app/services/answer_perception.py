"""A model pass over sampled answers: how each answer presents the brand and its competitors.

Sampling labels sentiment from a word list, which cannot tell "not the cheapest, but the most reliable" from a
complaint. This pass asks the configured writing model to read each answer once and return, per company, the
sentiment, the qualities the answer credits to it and the objections it raises. Results are stored on the mention,
so an answer is paid for once.
"""
from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.adapters.base import ProviderError
from app.intelligence import data as D
from app.models import AIAnswerMention, AIAnswerObservation, Brand
from app.services.content_studio import parse_json, pick_generator
from app.services.policy import reserve
from app.services.providers import ProviderNotConfigured, build_adapter, record_usage, usage_tokens
from app.services.usage import BudgetExceeded, check_budget

AI_OPERATION = "answer_perception"
METHOD = "ai"
BATCH = 4                # answers per model call
ANSWER_CHARS = 5000
SENTIMENTS = ("positive", "neutral", "negative")
INSTRUCTIONS = (
    "You label how an AI assistant's answer presents each named company. Use only what the answer says about that "
    "company. Do not add general knowledge. Reply with JSON only.\n"
    "For every company listed for an answer return:\n"
    '- "sentiment": "positive" when the answer recommends or praises it, "negative" when it warns against it or '
    'mostly lists drawbacks, otherwise "neutral", including when it is only named.\n'
    '- "attributes": up to 4 qualities the answer credits to that company, each a lowercase label of 1 to 3 words '
    'such as "easy to use" or "low price". Reuse a label from known_labels when it means the same.\n'
    '- "objections": up to 3 drawbacks, limits or concerns the answer raises about that company, each a lowercase '
    "phrase of at most 6 words.\n"
    "Leave a list empty when the answer says nothing of that kind.\n"
    'Return {"answers": [{"id": 1, "companies": [{"name": "...", "sentiment": "...", "attributes": [], '
    '"objections": []}]}]}.'
)
NOTES = {
    "how": "The writing model reads each sampled answer once and returns, for every tracked company it names, the "
           "sentiment, the qualities credited to it and the objections raised.",
    "scope": "Counts cover answers analysed in the selected period. Answers not analysed yet keep the word-list "
             "sentiment and are left out here.",
    "caveat": "Labels are the model's reading of an AI answer, not customer opinion. Open the answer before acting "
              "on a single objection.",
}


def _label(value: Any, words: int) -> str:
    text = re.sub(r"[^\w\s'&/+-]", " ", str(value or "").lower())
    text = re.sub(r"\s+", " ", text).strip(" -'")[:60]
    return text if text and len(text.split()) <= words else ""


def _labels(values: Any, words: int, limit: int) -> list[str]:
    out: list[str] = []
    for value in values if isinstance(values, list) else []:
        label = _label(value, words)
        if label and label not in out:
            out.append(label)
    return out[:limit]


def pending(db: Session, brand: Brand, limit: int | None = None) -> list[AIAnswerObservation]:
    """Answers in the latest run that name a tracked company and have not been read by the model yet."""
    runs = D.latest_runs(db, brand.id, 1)
    if not runs:
        return []
    waiting = (select(AIAnswerMention.observation_id).where(AIAnswerMention.brand_id == brand.id,
                                                            AIAnswerMention.sentiment_method != METHOD))
    stmt = (select(AIAnswerObservation)
            .where(AIAnswerObservation.brand_id == brand.id, AIAnswerObservation.run_id == runs[0],
                   AIAnswerObservation.error.is_(None), AIAnswerObservation.id.in_(waiting))
            .order_by(desc(AIAnswerObservation.observed_at), AIAnswerObservation.id))
    rows = [o for o in db.scalars(stmt.limit(limit) if limit else stmt).all() if (o.answer_text or "").strip()]
    return rows


def _vocabulary(db: Session, brand: Brand) -> list[str]:
    counts: Counter[str] = Counter()
    for perception in db.scalars(select(AIAnswerMention.perception).where(
            AIAnswerMention.brand_id == brand.id, AIAnswerMention.perception.isnot(None))
            .order_by(desc(AIAnswerMention.created_at)).limit(2000)).all():
        counts.update((perception or {}).get("attributes") or [])
    return [label for label, _ in counts.most_common(40)]


def _messages(batch: list[tuple[AIAnswerObservation, list[AIAnswerMention]]], vocabulary: list[str]) -> list[dict[str, str]]:
    answers = [{"id": i + 1, "companies": [m.entity_name for m in mentions], "answer": (o.answer_text or "")[:ANSWER_CHARS]}
               for i, (o, mentions) in enumerate(batch)]
    return [{"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": json.dumps({"known_labels": vocabulary, "answers": answers}, ensure_ascii=False)}]


def _apply(payload: dict[str, Any], batch: list[tuple[AIAnswerObservation, list[AIAnswerMention]]]) -> tuple[int, int]:
    """Store what the model returned. An answer it skipped stays unread so a later run can retry it."""
    answers = mentions_updated = 0
    for row in payload.get("answers") or []:
        if not isinstance(row, dict) or type(row.get("id")) is not int or not 1 <= row["id"] <= len(batch):
            continue
        obs, mentions = batch[row["id"] - 1]
        if any(m.sentiment_method == METHOD for m in mentions):
            continue      # the model repeated an id
        found = {str(c.get("name") or "").strip().lower(): c for c in row.get("companies") or [] if isinstance(c, dict)}
        for mention in mentions:
            company = found.get(mention.entity_name.lower()) or {}
            if company.get("sentiment") in SENTIMENTS:
                mention.sentiment = company["sentiment"]
            mention.sentiment_method = METHOD
            mention.perception = {"attributes": _labels(company.get("attributes"), 3, 4),
                                  "objections": _labels(company.get("objections"), 6, 3)}
            mentions_updated += 1
            if mention.entity_type == "brand":
                obs.sentiment = mention.sentiment
        answers += 1
    return answers, mentions_updated


def analyze(db: Session, brand: Brand, *, job_id: uuid.UUID | None = None, limit: int = 200,
            progress: Callable[[int, str], Any] | None = None) -> dict[str, Any]:
    """Read up to `limit` pending answers. Raises ProviderNotConfigured when no writing model is selected."""
    todo = pending(db, brand, limit)
    if not todo:
        return {"answers_analysed": 0, "mentions_updated": 0, "calls": 0, "remaining": 0,
                "note": "Every answer in the latest run that names a tracked company has already been read."}
    conn = pick_generator(db, brand.id)
    adapter = build_adapter(conn)
    model = adapter.config.get("analysis_model") or adapter.config.get("model")
    by_obs: dict[uuid.UUID, list[AIAnswerMention]] = {}
    for mention in db.scalars(select(AIAnswerMention).where(AIAnswerMention.observation_id.in_([o.id for o in todo]))
                              .order_by(AIAnswerMention.position.nulls_last(), AIAnswerMention.id)).all():
        by_obs.setdefault(mention.observation_id, []).append(mention)
    work = [(o, by_obs[o.id]) for o in todo if by_obs.get(o.id)]
    vocabulary = _vocabulary(db, brand)
    done = updated = calls = 0
    stopped = None
    for start in range(0, len(work), BATCH):
        batch = work[start:start + BATCH]
        try:
            check_budget(db, brand)
            with reserve(db, "ai_calls", 1, brand_id=brand.id, job_id=job_id, operation=AI_OPERATION):
                turn = adapter.chat(_messages(batch, vocabulary))  # type: ignore[attr-defined]
        except (BudgetExceeded, ProviderError) as exc:
            if not calls:
                raise
            stopped = str(exc)[:300]
            break
        calls += 1
        tin, tout = usage_tokens(turn.usage)
        record_usage(db, brand_id=brand.id, provider_key=conn.provider_key, operation=AI_OPERATION,
                     connection_id=conn.id, job_id=job_id, units=tin + tout, unit_type="tokens",
                     tokens_in=tin, tokens_out=tout, details={"model": model})
        answers, mentions = _apply(parse_json(turn.text or ""), batch)
        done += answers
        updated += mentions
        for _, rows in batch:
            for mention in rows:
                vocabulary.extend(a for a in (mention.perception or {}).get("attributes") or [] if a not in vocabulary)
        del vocabulary[60:]
        db.commit()
        if progress:
            progress(int(95 * min(len(work), start + BATCH) / len(work)), f"Read {min(len(work), start + BATCH)} of {len(work)} answers")
    return {"answers_analysed": done, "mentions_updated": updated, "calls": calls, "model": model,
            "remaining": len(pending(db, brand)), "stopped": stopped}


def summary(db: Session, brand: Brand, days: int = 28) -> dict[str, Any]:
    """Per company: how analysed answers present it, the qualities credited most and the objections raised most."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.execute(select(AIAnswerMention, AIAnswerObservation.id, AIAnswerObservation.observed_at)
                      .join(AIAnswerObservation, AIAnswerObservation.id == AIAnswerMention.observation_id)
                      .where(AIAnswerMention.brand_id == brand.id, AIAnswerMention.sentiment_method == METHOD,
                             AIAnswerObservation.observed_at >= since)
                      .order_by(desc(AIAnswerObservation.observed_at))).all()
    entities: dict[tuple[str, str], dict[str, Any]] = {}
    answers: set[uuid.UUID] = set()
    for mention, obs_id, _ in rows:
        answers.add(obs_id)
        entry = entities.setdefault((mention.entity_type, mention.entity_name), {
            "name": mention.entity_name, "type": mention.entity_type, "answers": 0,
            "positive": 0, "neutral": 0, "negative": 0, "attributes": Counter(), "objections": Counter(), "examples": {}})
        entry["answers"] += 1
        entry[mention.sentiment if mention.sentiment in SENTIMENTS else "neutral"] += 1
        perception = mention.perception or {}
        entry["attributes"].update(perception.get("attributes") or [])
        for objection in perception.get("objections") or []:
            entry["objections"][objection] += 1
            entry["examples"].setdefault(objection, {"observation_id": str(obs_id), "snippet": mention.context_snippet})
    ordered = sorted(entities.values(), key=lambda e: (e["type"] != "brand", -e["answers"], e["name"].lower()))[:12]
    try:
        pick_generator(db, brand.id)
        model_ready = True
    except ProviderNotConfigured:
        model_ready = False
    return {
        "days": days, "analysed_answers": len(answers), "pending_answers": len(pending(db, brand)),
        "model_ready": model_ready,
        "entities": [{
            "name": e["name"], "type": e["type"], "answers": e["answers"],
            "positive": e["positive"], "neutral": e["neutral"], "negative": e["negative"],
            "attributes": [{"label": label, "count": count} for label, count in e["attributes"].most_common(8)],
            "objections": [{"label": label, "count": count, **e["examples"][label]}
                           for label, count in e["objections"].most_common(6)],
        } for e in ordered],
        "methodology": NOTES,
    }
