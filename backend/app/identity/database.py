from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool(
    conninfo="",
    min_size=0,
    max_size=12,
    open=False,
    kwargs={"row_factory": dict_row, "application_name": "seenmesh_identity"},
)


@contextmanager
def connect():
    # libpq reads PGHOST, PGDATABASE and the restricted console role from the environment.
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
    with psycopg.connect() as db:
        install(db)


if __name__ == "__main__":
    migrate()
