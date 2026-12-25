"""One-time, explicit promotion of reviewed settings from a single installation.

Run with a migration login. No website grants, custom endpoints, credentials,
user-defined labels or feed URLs are imported. The source rows are retained.
"""
import argparse
import re

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.adapters.registry import get_adapter_class
from app.api.routes.integrations import validate_fields
from app.core.db import get_engine
from app.models.provider import ProviderConnection, SystemProvider
from app.services.providers import RETIRED_PROVIDERS, WEBSITE_PROVIDERS, env_destination_matches

# Additional adapters require review of their destination and configuration fields.
REVIEWED = {
    "apify_linkedin_posts", "apify_semrush_backlinks", "dataforseo_backlinks", "dataforseo_labs",
    "openai", "gemini", "semrush_backlinks", "semrush_keywords", "serpapi_ai", "serpapi_bing",
    "serpapi_extract", "serpapi_serp", "serpapi_tiktok", "serpapi_youtube",
}


def import_settings(db: Session, expected: int):
    db.execute(text("LOCK TABLE system_providers IN EXCLUSIVE MODE"))
    if db.scalar(select(SystemProvider.id).limit(1)):
        raise ValueError("System providers already exist. Refusing to replace settings.")
    old = ProviderConnection
    rows = db.execute(select(old.account_id, old.provider_key, old.config, old.created_at, old.is_enabled,
                             old.analysis_model_choice, old.chat_model_choice, old.visibility_models)
                      .where(old.provider_key.not_in(WEBSITE_PROVIDERS | RETIRED_PROVIDERS))
                      .order_by(old.created_at, old.id)).all()
    if len(rows) != expected or len({r.account_id for r in rows}) != 1:
        raise ValueError("Expected one owner and the reviewed number of provider rows.")
    for row in rows:
        key = row.provider_key
        if key not in REVIEWED or not env_destination_matches(key, row.config):
            raise ValueError(f"Review provider and destination before import: {key}")
        cls = get_adapter_class(key)
        config = dict(row.config)
        config.pop("base_url", None)
        preferred = config.pop("use_for_analysis", False)
        validate_fields(cls, config)
        models = [row.analysis_model_choice, row.chat_model_choice, config.get("model"),
                  config.get("analysis_model"), *(row.visibility_models or [])]
        if any(m and not re.fullmatch(r"[A-Za-z0-9._:/+-]{1,120}", m) for m in models):
            raise ValueError("Review model identifiers before import.")
        if preferred is True:
            config["use_for_analysis"] = True
        db.add(SystemProvider(provider_key=key, category=cls.category, config=config,
                              display_name=cls.display_name, created_at=row.created_at, is_enabled=row.is_enabled,
                              analysis_model_choice=row.analysis_model_choice, chat_model_choice=row.chat_model_choice,
                              visibility_models=row.visibility_models))
    db.flush()
    print(f"Validated {len(rows)} standard configurations from one owner.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with Session(get_engine()) as session:
        import_settings(session, args.expected)
        if args.apply:
            session.commit()
            print("Imported system settings.")
        else:
            print("Dry run only. No changes saved.")
