"""Install tenant isolation and directory permissions after core migrations, as the schema owner."""
import hashlib
import os

from psycopg import sql
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.models import Base
from app.models import provider  # register provider tables for tenant isolation


def constraint(table, columns):
    return "tenant_fk_" + hashlib.sha256((table + ":" + ",".join(columns)).encode()).hexdigest()[:20]


def install_hosted_membership(conn):
    run = conn.exec_driver_sql
    # First-time invitees have no core user until their first dashboard request.
    run("""CREATE OR REPLACE FUNCTION seenmesh_member_enabled(account uuid, person uuid)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        SELECT EXISTS (SELECT FROM public.organizations o WHERE o.cloud_id=account AND o.active)
          AND NOT EXISTS (SELECT FROM public.users u LEFT JOIN public.account_memberships m
            ON m.account_id=account AND m.user_id=u.id WHERE u.tenant_id=account AND u.id=person
            AND (NOT u.is_active OR m.is_active IS DISTINCT FROM true))
        $$""")
    run("""CREATE OR REPLACE FUNCTION seenmesh_reinvite_member(account uuid, person uuid)
        RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        INSERT INTO public.account_memberships(tenant_id,account_id,user_id,role,is_active)
        SELECT account,account,u.id,'member',true FROM public.users u
        WHERE u.tenant_id=account AND u.id=person AND u.is_active
        ON CONFLICT(account_id,user_id) DO UPDATE SET is_active=true
        $$""")
    for name in ("seenmesh_member_enabled", "seenmesh_reinvite_member"):
        run(f"REVOKE ALL ON FUNCTION {name}(uuid,uuid) FROM PUBLIC")
        run(f"GRANT EXECUTE ON FUNCTION {name}(uuid,uuid) TO seenmesh_directory")


def install_account_directory(conn):
    install_hosted_membership(conn)
    run = conn.exec_driver_sql
    run("""CREATE OR REPLACE FUNCTION register_seenmesh_workspace(org uuid, label text, token_limit bigint, job_limit int)
           RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
           BEGIN
             INSERT INTO organizations(cloud_id,name,monthly_token_limit,max_running_jobs) VALUES(org,label,token_limit,job_limit)
             ON CONFLICT(cloud_id) DO UPDATE SET name=excluded.name,active=true,monthly_token_limit=excluded.monthly_token_limit,
                    max_running_jobs=excluded.max_running_jobs;
           END $$""")
    run(
        "REVOKE ALL ON FUNCTION register_seenmesh_workspace(uuid,text,bigint,int) FROM PUBLIC"
    )
    run(
        "GRANT EXECUTE ON FUNCTION register_seenmesh_workspace(uuid,text,bigint,int) TO seenmesh_directory"
    )
    run(
        "CREATE OR REPLACE FUNCTION retire_seenmesh_workspace(org uuid) RETURNS void LANGUAGE sql SECURITY DEFINER "
        "SET search_path=pg_catalog,public AS $$ UPDATE organizations SET active=false WHERE cloud_id=org $$"
    )
    run("REVOKE ALL ON FUNCTION retire_seenmesh_workspace(uuid) FROM PUBLIC")
    run("GRANT EXECUTE ON FUNCTION retire_seenmesh_workspace(uuid) TO seenmesh_directory")


def migrate_legacy_names(conn):
    """Adopt an existing shared database without resetting ownership or sequence state."""
    run = conn.exec_driver_sql
    # Roles are cluster-wide. Only rename them when this database has our old
    # tenant function. A naming conflict must abort the entire transaction.
    if not run("SELECT to_regprocedure('public.growos_tenant()') IS NOT NULL").scalar_one():
        return
    for old, new in (("growos_runtime", "seenmesh_runtime"), ("growos_console", "seenmesh_directory")):
        if run("SELECT 1 FROM pg_roles WHERE rolname=%s", (old,)).scalar():
            run(f"ALTER ROLE {old} RENAME TO {new}")

    # RENAME preserves stored references (including tenant column defaults
    # and policies). The installer below refreshes SQL bodies and GUC names.
    run("ALTER SEQUENCE IF EXISTS public.growos_org_seq RENAME TO seenmesh_org_seq")
    run("ALTER VIEW IF EXISTS public.growos_due_workspaces RENAME TO seenmesh_due_workspaces")
    run("ALTER VIEW IF EXISTS public.growos_workspace_directory RENAME TO seenmesh_workspace_directory")
    for name, args in (
        ("growos_tenant", ""),
        ("growos_org_id", ""),
        ("growos_member_enabled", "uuid,uuid"),
        ("growos_reinvite_member", "uuid,uuid"),
        ("register_growos_workspace", "uuid,text,bigint,integer"),
        ("retire_growos_workspace", "uuid"),
    ):
        signature = f"public.{name}({args})"
        if run("SELECT to_regprocedure(%s) IS NOT NULL", (signature,)).scalar_one():
            run(f"ALTER FUNCTION {signature} RENAME TO {name.replace('growos', 'seenmesh')}")


def role_password(key, expected_role):
    # Use the same decoded password as the application. Parser errors can
    # contain the original URL, so only report the name of the setting.
    try:
        url = make_url(os.environ[key])
    except (ArgumentError, ValueError):
        raise ValueError(f"Invalid PostgreSQL URL in {key}") from None
    if url.get_backend_name() != "postgresql" or url.username != expected_role or not url.password:
        raise ValueError(f"{key} requires a PostgreSQL URL with a password for {expected_role}")
    return url.password


def install(conn):
    run = conn.exec_driver_sql
    roles = {
        "seenmesh_runtime": role_password("RUNTIME_DATABASE_URL", "seenmesh_runtime"),
        "seenmesh_directory": role_password("DIRECTORY_DATABASE_URL", "seenmesh_directory"),
    }
    run("SELECT pg_advisory_xact_lock(714216300)")
    migrate_legacy_names(conn)
    metadata = inspect(conn)
    system_tables = ("system_providers", "system_model_catalogs")
    tables = sorted(set(Base.metadata.tables) - {"organizations", "account_policies", *system_tables})
    # New roles are non-owner logins. Runtime has no grants on the private Cloud tables.
    for role, password in roles.items():
        if not run("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).scalar():
            run(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOBYPASSRLS")
        # Keep passwords out of SQLAlchemy's statement log and exception text.
        with conn.connection.driver_connection.cursor() as cursor:
            cursor.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
    run("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    run("GRANT CREATE, USAGE ON SCHEMA public TO seenmesh_directory")
    run("GRANT USAGE ON SCHEMA public TO seenmesh_runtime")
    run("ALTER TABLE organizations DROP CONSTRAINT IF EXISTS ck_organization_singleton")
    run("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS cloud_id uuid UNIQUE")
    run("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS monthly_token_limit bigint NOT NULL DEFAULT 0")
    run("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS max_running_jobs int NOT NULL DEFAULT 4 CHECK(max_running_jobs > 0)")
    run("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true")
    run("CREATE SEQUENCE IF NOT EXISTS seenmesh_org_seq START 2")
    run("ALTER TABLE organizations ALTER COLUMN id SET DEFAULT nextval('seenmesh_org_seq')")
    run("CREATE OR REPLACE FUNCTION seenmesh_tenant() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT nullif(current_setting('seenmesh.tenant',true),'')::uuid $$")
    run("CREATE OR REPLACE VIEW seenmesh_workspace_directory AS SELECT cloud_id AS id FROM organizations WHERE cloud_id IS NOT NULL AND active")
    run("GRANT SELECT ON seenmesh_workspace_directory, organizations TO seenmesh_runtime")
    run("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    run("DROP POLICY IF EXISTS workspace ON organizations")
    run("CREATE POLICY workspace ON organizations TO seenmesh_runtime USING(cloud_id=seenmesh_tenant())")
    run("CREATE UNIQUE INDEX IF NOT EXISTS org_identity ON organizations(cloud_id,id)")
    # The directory can provision policy even before registering the organization.
    # Workers and the public API can only read the currently bound account.
    run("ALTER TABLE account_policies ENABLE ROW LEVEL SECURITY")
    run("DROP POLICY IF EXISTS workspace ON account_policies")
    run("CREATE POLICY workspace ON account_policies FOR SELECT TO seenmesh_runtime USING(account_id=seenmesh_tenant())")
    run("DROP POLICY IF EXISTS provision ON account_policies")
    run("CREATE POLICY provision ON account_policies TO seenmesh_directory USING(true) WITH CHECK(true)")
    run("GRANT SELECT ON account_policies TO seenmesh_runtime")
    run("GRANT SELECT, INSERT, UPDATE ON account_policies TO seenmesh_directory")
    # Customer sessions and workers may resolve providers but cannot edit the installation.
    for table in system_tables:
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"REVOKE ALL ON {table} FROM PUBLIC, seenmesh_runtime")
        run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO seenmesh_directory")
        run(f"DROP POLICY IF EXISTS manage ON {table}")
        run(f"CREATE POLICY manage ON {table} TO seenmesh_directory USING(true) WITH CHECK(true)")
    run("GRANT SELECT ON system_providers TO seenmesh_runtime")
    run("DROP POLICY IF EXISTS resolve ON system_providers")
    run("CREATE POLICY resolve ON system_providers FOR SELECT TO seenmesh_runtime USING(true)")
    for table in tables:
        columns = {c["name"] for c in metadata.get_columns(table)}
        if "tenant_id" not in columns:
            # Prevent silently assigning an existing self-hosted customer's data to another org.
            if run(f"SELECT EXISTS(SELECT FROM {table})").scalar():
                raise ValueError(f"Unassigned rows in {table}. Use a dedicated shared database.")
            run(f"ALTER TABLE {table} ADD COLUMN tenant_id uuid NOT NULL DEFAULT seenmesh_tenant() REFERENCES organizations(cloud_id)")
            if "account_id" in columns:
                run(f"ALTER TABLE {table} ADD CHECK (account_id = tenant_id)")
        run(f"CREATE INDEX IF NOT EXISTS tenant_idx_{table} ON {table}(tenant_id)")
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"DROP POLICY IF EXISTS workspace ON {table}")
        run(f"CREATE POLICY workspace ON {table} TO seenmesh_runtime USING(tenant_id=seenmesh_tenant()) WITH CHECK(tenant_id=seenmesh_tenant())")
        run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO seenmesh_runtime")
    # A worker may settle an outstanding hold once. It cannot move or erase usage.
    run("REVOKE UPDATE, DELETE ON usage_entries FROM seenmesh_runtime")
    run("GRANT UPDATE(actual, settled_at) ON usage_entries TO seenmesh_runtime")
    run("DROP POLICY IF EXISTS settle_usage ON usage_entries")
    run("CREATE POLICY settle_usage ON usage_entries AS RESTRICTIVE FOR UPDATE TO seenmesh_runtime "
        "USING (actual IS NULL) WITH CHECK (actual IS NOT NULL AND settled_at IS NOT NULL)")
    install_account_directory(conn)
    run("CREATE OR REPLACE VIEW seenmesh_due_workspaces AS SELECT DISTINCT j.tenant_id AS id, j.task_type "
        "FROM collection_jobs j JOIN organizations o ON o.cloud_id=j.tenant_id "
        "WHERE o.active AND j.status='queued' AND j.scheduled_at <= now()")
    run("GRANT SELECT ON seenmesh_due_workspaces TO seenmesh_runtime")
    # An ordinary FK accepts a parent's ID even when RLS hides that row. Pair each
    # relation with its tenant so inserts and updates also preserve ownership.
    # The legacy account_id column identifies the organization in shared deployments.
    # Keep the user_id relation to the person, and replace only the old ownership relation.
    for fk in metadata.get_foreign_keys("account_memberships"):
        if fk["referred_table"] == "users" and "personal_account_id" in fk["referred_columns"]:
            identifier = sql.Identifier(fk["name"]).as_string(conn.connection.driver_connection)
            run(f"ALTER TABLE account_memberships DROP CONSTRAINT {identifier}")
    if not run("SELECT 1 FROM pg_constraint WHERE conrelid='account_memberships'::regclass "
               "AND conname='membership_organization'").scalar():
        run("ALTER TABLE account_memberships ADD CONSTRAINT membership_organization "
            "FOREIGN KEY(account_id) REFERENCES organizations(cloud_id)")
    metadata.clear_cache()
    for table in tables:
        for fk in metadata.get_foreign_keys(table):
            parent = fk["referred_table"]
            cols, refs = fk["constrained_columns"], fk["referred_columns"]
            if parent not in tables or "tenant_id" in cols:
                continue
            name = constraint(table, cols)
            index = constraint(parent, refs) + "_idx"
            if not run("SELECT 1 FROM pg_constraint WHERE conname=%s AND conrelid=%s::regclass", (name, table)).scalar():
                run(f"CREATE UNIQUE INDEX IF NOT EXISTS {index} ON {parent}(tenant_id,{','.join(refs)})")
                run(f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY(tenant_id,{','.join(cols)}) "
                    f"REFERENCES {parent}(tenant_id,{','.join(refs)}) DEFERRABLE INITIALLY DEFERRED")
    for table, col in (("users","email"), ("collection_jobs","idempotency_key"), ("submission_targets","slug")):
        for unique in metadata.get_unique_constraints(table):
            if unique["column_names"] == [col]:
                run(f'ALTER TABLE {table} DROP CONSTRAINT "{unique["name"]}"')
        for index in metadata.get_indexes(table):
            if index["unique"] and index["column_names"] == [col] and not index.get("duplicates_constraint"):
                run(f'DROP INDEX IF EXISTS "{index["name"]}"')
        run(f"CREATE UNIQUE INDEX IF NOT EXISTS tenant_unique_{table}_{col} ON {table}(tenant_id,{col})")
    run("CREATE OR REPLACE FUNCTION seenmesh_org_id() RETURNS int LANGUAGE sql STABLE AS "
        "$$ SELECT id FROM organizations WHERE cloud_id=seenmesh_tenant() $$")
    run("ALTER TABLE users ALTER COLUMN organization_id SET DEFAULT seenmesh_org_id()")
    if not run("SELECT 1 FROM pg_constraint WHERE conname='user_cloud_organization'").scalar():
        run("ALTER TABLE users ADD CONSTRAINT user_cloud_organization FOREIGN KEY(tenant_id,organization_id) REFERENCES organizations(cloud_id,id)")
    # Grant only core-generated sequence privileges (never the Cloud login sequences).
    for table in tables:
        for col in metadata.get_columns(table):
            if "nextval(" in str(col["default"]):
                sequence = run("SELECT pg_get_serial_sequence(%s,%s)", (table,col["name"])).scalar()
                if sequence:
                    run(f"GRANT USAGE ON SEQUENCE {sequence} TO seenmesh_runtime")


if __name__ == "__main__":
    with create_engine(os.environ["DATABASE_URL"]).begin() as connection:
        install(connection)
