# Developing Seenmesh

See [Architecture](ARCHITECTURE.md) for the data model, adapters and services. Run commands from the repository root. Use a disposable installation for integration tests. Set `E2E_BASE_URL` to its dashboard URL and `E2E_TOKEN` to its test system token for authenticated browser tests.

## Tests

```bash
# backend unit tests (no database needed) — runs inside the built image
docker compose build migrate
docker run --rm -v "$PWD/backend:/app" -w /app \
  -e APP_SECRET_KEY=test-secret-key-0123456789abcdef0123456789abcdef \
  -e DATABASE_URL=postgresql+psycopg://x:y@localhost/z \
  seenmesh-backend python -m pytest -q -p no:cacheprovider

# queue integration tests against a disposable, migrated test deployment only
docker compose exec -e RUN_DB_TESTS=1 api python -m pytest -q -p no:cacheprovider tests/test_queue_integration.py

# frontend type check / build
(cd frontend && npm ci && npm run typecheck && npm run build)

# Playwright smoke test against a running stack
(cd frontend && npx playwright install chromium && npm run test:e2e)
```

## Database migrations

Compose runs migrations through the `migrate` service on startup. After changing models, generate a migration against your development database and review the file before applying it.

```bash
docker compose run --rm -v "$PWD/backend:/app" -u root migrate alembic revision --autogenerate -m "describe change"
```

## Multi-account directory deployments

Core also provides a multi-tenant account directory for shared deployments. In this mode Core serves the registration, login, session, profile and account-switching routes. It keeps the directory login IDs and session format. Workspace UUIDs derive from the account UUID and directory user ID, so a domain change leaves them intact. Older domain-based UUIDs need a one-time migration to retain their user-specific associations.

Use three connection URLs for a dedicated shared database. Store the administrator URL in `MIGRATION_DATABASE_URL`, the tenant-scoped `seenmesh_runtime` URL in `DATABASE_URL` and the account directory URL in `DIRECTORY_DATABASE_URL`. The directory connection uses libpq format, for example `postgresql://seenmesh_directory:replace-with-a-random-password@db:5432/seenmesh`.

1. For migrations, map `MIGRATION_DATABASE_URL` to the process's `DATABASE_URL` and the tenant login to `RUNTIME_DATABASE_URL`. Pass `DIRECTORY_DATABASE_URL` unchanged. Run Alembic, then `python -m app.identity.tenancy` to configure the restricted roles.
2. Run `python -m app.identity.database` with `DIRECTORY_DATABASE_URL` to install the account directory.
3. Start the API with `IDENTITY_MODE=directory`, `SHARED_CLOUD=true`, the public `CLOUD_ISSUER` URL, the tenant-scoped `DATABASE_URL` and `DIRECTORY_DATABASE_URL`. Give workers only the tenant-scoped database URL. Serve dashboard assets on the same origin.

For directory mode, build the frontend with `VITE_SEENMESH_EDITION=cloud` (or pass `--build-arg VITE_SEENMESH_EDITION=cloud` when building its Dockerfile). Serve the SPA at `/` and its brand and account routes. Proxy the authentication, personal profile, and legacy `/dashboard` routes to the API. The account switcher saves its selection per login user, and each tab binds product requests to the account it displays.

## Hosted workspace login

The private cloud Compose deployment runs one dashboard, API, database and worker pool across organizations. Browser login is delegated to Seenmesh Cloud. Its provisioner sets
`CLOUD_ISSUER`, `CLOUD_CLIENT_ID`, `CLOUD_CLIENT_SECRET`, and the HTTPS `PUBLIC_BASE_URL`.
The cloud organization owner administers the workspace. Other cloud members first open the
workspace, then a workspace admin assigns their brand roles in Team. Self-hosted installations
use the existing sign-in options when `CLOUD_CLIENT_ID` is empty.

## Account usage and optional limits

The authenticated `GET /api/usage/workspace` endpoint reports usage across the selected account. By default it shows the current UTC calendar month. Standalone installations need no plan, payment service or external account policy. Per-brand AI token budgets remain available under Settings.

A deployment can provision an `account_policies` row for an account. It supplies an enabled flag, an inclusive `starts_at`, an exclusive `ends_at` and a limits object. The numeric fields are `brands`, `jobs`, `concurrent_jobs`, `checks`, `ai_calls`, `provider_requests`, `crawl_urls`, `max_crawl_urls` and `storage_bytes`. The `schedule_intervals` object maps task names to allowed intervals in minutes. The `auto_start_tasks` array selects enabled defaults for new brands. Installations that require limits on every account should provision the rows and set `REQUIRE_ACCOUNT_POLICY=true` for the API and all workers. Missing policies then block new work.

Use `app.services.policy.reserve` before dispatching metered external work. Reservations are committed independently under a PostgreSQL account and metric lock. Settle the actual amount or release undispatched work with `settle(0)`. Failed attempts and unsettled holds count toward the period. Job attempts are recorded in the same transaction as the queue claim. Account usage survives brand deletion. Raw data usage measures bytes written during the period.

Run `python -m pytest -q tests/test_account_policy.py` with `RUN_DB_TESTS=1` against a disposable, migrated PostgreSQL database to exercise concurrent admission, settlement, retries, downgrades and expiry.
