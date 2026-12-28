-- Cloud sign-in and the workspace directory.
--   cloud_logins     one row per person who can sign in to Cloud
--   cloud_workspaces one row per workspace, owned by a login
-- Core's own "users" table holds a person's role inside one workspace.

-- Adopt installations created with the earlier table names. Every step is a no-op on a current schema.
DO $$
DECLARE
  item record;
  entry record;
  wanted text;
  earlier constant text := '^(auth_user|console_(organization|account)_members|console_(organization|account|workspacepreference|googleidentity)|hosted_(session|google_flow|email_challenge|email))_';
BEGIN
  FOR item IN SELECT * FROM (VALUES
      ('auth_user', 'cloud_logins'),
      ('console_account', 'cloud_workspaces'),
      ('console_account_members', 'cloud_workspace_members'),
      ('console_workspacepreference', 'cloud_workspace_preferences'),
      ('console_googleidentity', 'cloud_google_identities'),
      ('hosted_session', 'cloud_sessions'),
      ('hosted_google_flow', 'cloud_google_flows'),
      ('hosted_email_challenge', 'cloud_email_challenges')) AS names(old, new)
  LOOP
    IF to_regclass('public.' || item.old) IS NOT NULL AND to_regclass('public.' || item.new) IS NULL THEN
      EXECUTE format('ALTER TABLE public.%I RENAME TO %I', item.old, item.new);
    END IF;
  END LOOP;

  -- The old console kept its own permission, session and single sign-on tables. Nothing reads them.
  FOR item IN SELECT c.relname FROM pg_class c
      WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relname IN (
        'auth_group', 'auth_group_permissions', 'auth_permission', 'auth_user_groups',
        'auth_user_user_permissions', 'django_admin_log', 'django_content_type', 'django_migrations',
        'django_session', 'oauth2_provider_accesstoken', 'oauth2_provider_application',
        'oauth2_provider_devicegrant', 'oauth2_provider_grant', 'oauth2_provider_idtoken',
        'oauth2_provider_refreshtoken')
  LOOP
    EXECUTE format('DROP TABLE public.%I CASCADE', item.relname);
  END LOOP;

  IF EXISTS (SELECT FROM pg_attribute
      WHERE attrelid = to_regclass('public.cloud_logins') AND attname = 'username' AND NOT attisdropped) THEN
    ALTER TABLE public.cloud_logins ADD COLUMN name text;
    -- People without a saved name were shown by their old username.
    UPDATE public.cloud_logins
      SET name = coalesce(nullif(trim(concat_ws(' ', first_name, last_name)), ''), username);
    ALTER TABLE public.cloud_logins
      ALTER COLUMN name SET NOT NULL,
      ALTER COLUMN is_active SET DEFAULT true,
      ALTER COLUMN date_joined SET DEFAULT now(),
      DROP COLUMN username, DROP COLUMN first_name, DROP COLUMN last_name,
      DROP COLUMN is_superuser, DROP COLUMN is_staff;
    ALTER TABLE public.cloud_logins RENAME COLUMN password TO password_hash;
    ALTER TABLE public.cloud_logins RENAME COLUMN last_login TO last_login_at;
    ALTER TABLE public.cloud_logins RENAME COLUMN date_joined TO created_at;
  END IF;

  FOR item IN SELECT * FROM (VALUES
      ('cloud_workspace_members', 'account_id', 'workspace_id'),
      ('cloud_workspace_preferences', 'account_id', 'workspace_id'),
      ('cloud_email_challenges', 'full_name', 'name')) AS names(tbl, old, new)
  LOOP
    IF EXISTS (SELECT FROM pg_attribute
        WHERE attrelid = to_regclass('public.' || item.tbl) AND attname = item.old AND NOT attisdropped) THEN
      EXECUTE format('ALTER TABLE public.%I RENAME COLUMN %I TO %I', item.tbl, item.old, item.new);
    END IF;
  END LOOP;

  -- Name keys, checks, indexes and sequences after the table they now belong to.
  FOR item IN SELECT c.oid, c.relname FROM pg_class c
      WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relname IN (
        'cloud_logins', 'cloud_workspaces', 'cloud_workspace_members', 'cloud_workspace_preferences',
        'cloud_google_identities', 'cloud_sessions', 'cloud_google_flows', 'cloud_email_challenges')
  LOOP
    FOR entry IN SELECT k.conname, k.contype,
          (SELECT string_agg(a.attname, '_' ORDER BY keys.position)
           FROM unnest(k.conkey) WITH ORDINALITY AS keys(attnum, position)
           JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = keys.attnum) AS columns
        FROM pg_constraint k
        WHERE k.conrelid = item.oid AND k.contype IN ('p', 'u', 'f', 'c')
          AND k.conname ~ '^(auth_user|console_|hosted_)'
        ORDER BY k.conname
    LOOP
      wanted := left(item.relname || CASE entry.contype
          WHEN 'p' THEN '_pkey'
          WHEN 'u' THEN '_' || entry.columns || '_key'
          WHEN 'f' THEN '_' || entry.columns || '_fkey'
          ELSE coalesce('_' || entry.columns, '') || '_check' END, 63);
      IF to_regclass('public.' || quote_ident(wanted)) IS NULL AND NOT EXISTS (
          SELECT FROM pg_constraint WHERE conrelid = item.oid AND conname = wanted) THEN
        EXECUTE format('ALTER TABLE public.%I RENAME CONSTRAINT %I TO %I', item.relname, entry.conname, wanted);
      END IF;
    END LOOP;
    FOR entry IN SELECT c.relname, c.relkind FROM pg_class c
        WHERE c.relname ~ earlier AND (
          (c.relkind = 'i' AND c.oid IN (SELECT indexrelid FROM pg_index WHERE indrelid = item.oid))
          OR (c.relkind = 'S' AND c.oid IN (SELECT objid FROM pg_depend
              WHERE refobjid = item.oid AND classid = 'pg_class'::regclass AND deptype IN ('a', 'i'))))
        ORDER BY c.relname
    LOOP
      wanted := left(item.relname || '_' || regexp_replace(entry.relname, earlier, ''), 63);
      IF wanted <> entry.relname AND to_regclass('public.' || quote_ident(wanted)) IS NULL THEN
        EXECUTE format('ALTER %s public.%I RENAME TO %I',
          CASE entry.relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'INDEX' END, entry.relname, wanted);
      END IF;
    END LOOP;
  END LOOP;
END $$;

CREATE TABLE IF NOT EXISTS cloud_logins (
 id integer GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, email varchar(254) NOT NULL,
 name text NOT NULL, password_hash varchar(128) NOT NULL, is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(), last_login_at timestamptz,
 timezone varchar(64), verified_email varchar(254)
);
CREATE TABLE IF NOT EXISTS cloud_workspaces (
 id uuid PRIMARY KEY, name varchar(200) NOT NULL, owner_id integer NOT NULL REFERENCES cloud_logins,
 workspace_url varchar(200) NOT NULL,
 monthly_token_limit bigint NOT NULL CHECK(monthly_token_limit>=0),
 max_running_jobs integer NOT NULL CHECK(max_running_jobs>0)
);
CREATE TABLE IF NOT EXISTS cloud_workspace_members (
 id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES cloud_workspaces,
 user_id integer NOT NULL REFERENCES cloud_logins, UNIQUE(workspace_id,user_id)
);
CREATE TABLE IF NOT EXISTS cloud_workspace_preferences (
 user_id integer PRIMARY KEY REFERENCES cloud_logins, workspace_id uuid NOT NULL REFERENCES cloud_workspaces
);
CREATE TABLE IF NOT EXISTS cloud_google_identities (
 id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, subject varchar(255) NOT NULL UNIQUE,
 user_id integer NOT NULL UNIQUE REFERENCES cloud_logins
);
CREATE TABLE IF NOT EXISTS cloud_sessions (
 digest char(64) PRIMARY KEY, user_id integer NOT NULL REFERENCES cloud_logins ON DELETE CASCADE,
 expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS cloud_sessions_owner ON cloud_sessions(user_id);
CREATE INDEX IF NOT EXISTS cloud_sessions_expiry ON cloud_sessions(expires_at);
CREATE TABLE IF NOT EXISTS cloud_google_flows (
 state_digest char(64) PRIMARY KEY, browser_digest char(64) NOT NULL, verifier text NOT NULL,
 user_id integer REFERENCES cloud_logins ON DELETE CASCADE, target text NOT NULL, expires_at timestamptz NOT NULL
);

-- Email is the login key. Two people may share a display name.
CREATE UNIQUE INDEX IF NOT EXISTS cloud_logins_login_email ON cloud_logins(lower(email)) WHERE email <> '';
ALTER TABLE cloud_logins ADD COLUMN IF NOT EXISTS timezone varchar(64);
ALTER TABLE cloud_logins ADD COLUMN IF NOT EXISTS verified_email varchar(254);
CREATE TABLE IF NOT EXISTS cloud_email_challenges (
 browser_digest char(64) PRIMARY KEY, code_digest char(64) NOT NULL,
 email varchar(254) NOT NULL, name varchar(150), password_hash varchar(128) NOT NULL,
 user_id integer REFERENCES cloud_logins ON DELETE CASCADE, target text NOT NULL,
 attempts int NOT NULL DEFAULT 0, expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS cloud_email_challenges_expiry ON cloud_email_challenges(expires_at);
