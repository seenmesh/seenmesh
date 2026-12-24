import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool(
    conninfo=os.environ.get("DIRECTORY_DATABASE_URL", ""),
    min_size=0,
    max_size=12,
    open=False,
    kwargs={"row_factory": dict_row, "application_name": "seenmesh_identity"},
)


@contextmanager
def connect():
    if not os.environ.get("DIRECTORY_DATABASE_URL"):
        raise RuntimeError("Directory access requires DIRECTORY_DATABASE_URL")
    pool.open()
    with pool.connection() as db:
        yield db


def database():
    with connect() as db:
        yield db


def install(db):
    db.execute("SELECT pg_advisory_xact_lock(714216301)")
    db.execute(Path(__file__).with_name("schema.sql").read_text())


def migrate():
    with psycopg.connect(os.environ["DIRECTORY_DATABASE_URL"]) as db:
        install(db)


if __name__ == "__main__":
    migrate()
