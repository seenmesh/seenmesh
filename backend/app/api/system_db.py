"""Installation settings use the directory role in Cloud, never a customer session."""
import os
from functools import cache

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine


@cache
def _directory_engine():
    url = make_url(os.environ["DIRECTORY_DATABASE_URL"]).set(drivername="postgresql+psycopg")
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)


def system_db():
    engine = _directory_engine() if get_settings().shared_cloud else get_engine()
    with Session(engine, expire_on_commit=False) as db:
        yield db
