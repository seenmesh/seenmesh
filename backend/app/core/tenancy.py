"""Bind each shared-cloud transaction to the organization authorized by Cloud."""
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.core import account_scope  # register account-scoped ORM reads and writes
from app.core.config import get_settings

_worker_org = ContextVar("worker_organization", default=None)


@contextmanager
def worker_organization(org):
    token = _worker_org.set(org)
    try:
        yield
    finally:
        _worker_org.reset(token)


def active_worker_org():
    return _worker_org.get()


@event.listens_for(Session, "after_begin")
def apply_workspace(session, transaction, connection):
    if get_settings().shared_cloud:
        org = session.info.get("tenant_id") or active_worker_org()
        if org:
            connection.execute(text("SELECT set_config('seenmesh.tenant', :id, true)"), {"id": str(org)})
            session.info.update(tenant_id=org, account_id=org)


def bind_workspace(db, organization):
    org = UUID(str(organization))
    if db.info.get("tenant_id") not in (None, org):
        raise RuntimeError("Cannot change organization within a database session")
    db.info.update(tenant_id=org, account_id=org)
    # Also handles a transaction opened by an earlier dependency.
    db.execute(text("SELECT set_config('seenmesh.tenant', :id, true)"), {"id": str(org)})


def workspace_ids(queued=False, task_types=None):
    from app.core.db import get_engine
    if not get_settings().shared_cloud:
        return [None]
    with get_engine().connect() as connection:
        if queued:
            query = "SELECT id FROM seenmesh_due_workspaces"
            if task_types:
                query += " WHERE task_type = ANY(:types)"
            return list(connection.scalars(text(query + " GROUP BY id ORDER BY random()"), {"types": task_types}))
        return list(connection.scalars(text("SELECT id FROM seenmesh_workspace_directory ORDER BY random()")))


def verify_shared_database():
    """Fail startup if the application login could bypass the tenant boundary."""
    if not get_settings().shared_cloud:
        return
    from app.core.db import get_engine
    from app.models import Base
    with get_engine().connect() as conn:
        safe_role = conn.scalar(text(
            "SELECT current_user='seenmesh_runtime' AND NOT rolsuper AND NOT rolbypassrls "
            "FROM pg_roles WHERE rolname=current_user"))
        protected = set(conn.scalars(text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relrowsecurity AND NOT pg_has_role(c.relowner,'MEMBER')")))
    if not safe_role or set(Base.metadata.tables) - protected:
        raise RuntimeError("Shared SeenMesh requires a restricted runtime role and tenant row policies")
