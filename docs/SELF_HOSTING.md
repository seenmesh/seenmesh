# Self-hosting Seenmesh

Use the [quick start](../README.md#quick-start) for a fresh installation. Run Compose commands from the directory containing `docker-compose.yml`. If you already have data, read [Upgrading an existing deployment](#upgrading-an-existing-deployment) before changing credentials, project names or volumes.

## Deploy with Coolify

For a fresh installation, use a Git-based **Docker Compose** application. Coolify builds Seenmesh from the repository and routes HTTPS to the web service. You need a Coolify server with its proxy running and a hostname pointing to that server.

1. In your Coolify project, add a **Public Repository** application using `https://github.com/seenmesh/seenmesh` and the `main` branch. Choose the **Docker Compose** build pack, base directory `/` and Compose location `/docker-compose.yml`.
2. Under **General → Build pipeline**, enable **Preserve repository during deployment**. PostgreSQL mounts `scripts/postgres-entrypoint.sh` and the web service mounts `frontend/Caddyfile` from that checkout. Keep the default resource-specific network so the services can resolve `db` and `api`.
3. Under **Domains**, assign only the **web** service a domain such as `https://seenmesh.example.com:8888`. Replace the hostname with yours. The suffix tells the proxy which container port to use. Visitors open `https://seenmesh.example.com`.
4. Under **Environment Variables**, set the runtime values below before the first deploy. Run `openssl rand -hex 32` twice locally to generate independent values for the database password and application key. Store both securely for upgrades and recovery.

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | `postgresql+psycopg://seenmesh:<database-password>@db:5432/seenmesh` with the first generated value replacing the entire placeholder |
   | `APP_SECRET_KEY` | The second generated value |
   | `PUBLIC_BASE_URL` | Your public HTTPS origin, for example `https://seenmesh.example.com`, without the internal port |
   | `WEB_PORT` | `127.0.0.1:0` so Docker allocates a loopback-only host port while Coolify routes to container port 8888 |
   | `BOOTSTRAP_ADMIN_EMAIL` | Your first administrator’s email address |
   | `BOOTSTRAP_ADMIN_PASSWORD` | A unique password for that administrator |

5. Select **Deploy**. In the logs, confirm that `migrate` exits with code 0 and the other five services become healthy. Open `/api/health` on your public hostname and check for `{"status":"ok"}`. Sign in, remove both bootstrap variables in Coolify, and redeploy the same resource. Your administrator account persists.
6. To configure integrations, add the relevant keys from the [configuration template](../.env.example) to the resource’s environment and redeploy. Before upgrading, [back up the database and artifacts](BACKUP_RESTORE.md) and save your runtime secrets. Keep the same Coolify resource and its `pgdata` and `artifacts` volumes across deployments.

If the database or web service reports a file mount error, check the repository preservation setting. If the services are healthy but the hostname is unavailable, check DNS and the domain’s target service and port. [Coolify’s Docker Compose guide](https://coolify.io/docs/applications/builds/docker-compose)

## Verify the deployment

```bash
docker compose ps -a
curl -fsS http://localhost:8888/api/health
docker compose logs --tail 100 api worker crawler
```

The `migrate` service runs once and should exit with code 0. The database, API, worker, crawler and web services should be healthy. The health endpoint returns `{"status":"ok"}`. If startup fails, check `docker compose logs migrate db` first.

If you see a token prompt instead of email sign-in, check that both bootstrap variables were set before starting the API and run `docker compose up -d` after correcting them. Bootstrap values only apply while the initial account has no owner. Changing them later cannot reset an existing password.

Browse the [local API docs](http://localhost:8888/api/docs). For automation, generate an optional `APP_AUTH_TOKEN` with `openssl rand -hex 24` and send it as the `X-Auth-Token` header. Protect it like an administrator password. The authenticated `/api/health/worker` endpoint reports recent job activity and queue depth. An idle worker may have no recent job heartbeat.

## Access and security

- Compose publishes the dashboard on port 8888 by default. Caddy serves the frontend and proxies `/api`. The API and PostgreSQL have no host ports. For local-only access set `WEB_PORT=127.0.0.1:8888` in `.env`.
- For an HTTPS reverse proxy or Cloudflare Tunnel on the same host, point it to `http://localhost:8888` and set `PUBLIC_BASE_URL` to the external HTTPS origin. Register matching OAuth callbacks. Configure both Turnstile keys if you want to protect the browser forms.
- Keep `PUBLIC_SIGNUP_ENABLED=false` unless you intend to allow public registration. When enabled, visitors can create personal accounts at `/signup`. Standalone registration and invitations do not verify email ownership. Confirm the recipient before granting access. Users can optionally link Google from Profile.
- Keep `.env` private. Back up `APP_SECRET_KEY` with your [recovery materials](BACKUP_RESTORE.md). Losing it can make encrypted account grants unusable.
- The URL guard checks outbound destinations, redirects and resolved addresses for user-supplied URLs. Only add trusted internal services to `OUTBOUND_ALLOW_HOSTS`. The bundled crawler is restricted to the target domain.

## Configuration

Set API keys in the installation’s private `.env` file. See the [configuration template](../.env.example) for the variable names. All accounts on the installation share these keys. For example, `SERPAPI_API_KEY=first,second` rotates keys when adapters are created within each process. Spaces, empty entries and duplicate keys are ignored. Interchangeable API keys retry on HTTP 429. For paired credentials such as DataForSEO login and password, list the matching values in the same order. Incomplete pairs are skipped and requests never retry as a different user. Use one trusted endpoint for `OPENAI_COMPATIBLE_BASE_URL`.

### Installation settings

Core and Cloud use the same system provider and model catalog tables in their own databases. An installation administrator can change the settings for all accounts. Saved choices apply to subsequent work. Website logins, brand feeds, schedules, job history and usage stay with their original accounts. Credentials and endpoint addresses come from the deployment environment.

Upgrading leaves old account provider records in place for history. The new tables start empty so a customer’s settings cannot silently become system defaults. For a reviewed single-owner installation, run `python -m app.services.import_system_providers --expected N` in the migration environment after upgrading. Replace `N` with the number of reviewed standard configurations. The import validates a limited set of known adapters and excludes website logins and custom sources. Add `--apply` to import once. Review enabled schedules first because more accounts can now use paid services.

In **Data providers**, key and pair numbers follow the original comma positions, including gaps. Incomplete and duplicate entries are marked. Each manual test checks only the selected credential and may use provider quota or incur charges. The result shows the service, time, duration and troubleshooting hints. Hover over or focus a saved status to review the result without calling the provider again. Results are shared across deployment admins and reset when credentials or endpoints change. Credential values and raw provider responses stay out of the report.

Before upgrading, set deployment-owned keys for any integrations previously using saved keys. Old key records are ignored and retained for rollback. Keep `APP_SECRET_KEY` unchanged so encrypted account grants remain usable. After changes, run `docker compose up -d` to recreate affected services. Recheck status and run a small job to verify access.

| Variable | Purpose |
|---|---|
| `APP_SECRET_KEY` | Master key for credential encryption (at least 32 random characters) |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | Optional Cloudflare Turnstile keys for browser sign-in and registration. Configure both keys for the hostname in `PUBLIC_BASE_URL` or leave both blank. API clients can continue to use their access tokens directly. |
| `APP_AUTH_TOKEN` | Optional system access token for automation. Leave blank to disable token access. |
| `PUBLIC_BASE_URL` | Public URL, used for the Google OAuth redirect URI `…/api/integrations/google/oauth/callback` (register it on the OAuth client) |
| `WEB_PORT` | Host port for the UI (default 8888) |
| `WORKER_CONCURRENCY` | Parallel jobs per worker container |
| `CRAWL_MAX_URLS_DEFAULT`, `CRAWL_USER_AGENT` | Crawler defaults |

## Google Search Console and Google Analytics

Create one OAuth client for the installation.

1. Google Cloud Console → *APIs & Services* → enable **Google Search Console API**, **Google Analytics Data API** and
   **Google Analytics Admin API**.
2. *OAuth consent screen* → add your Google account as a test user (or publish it for your Workspace).
3. *Credentials* → *Create OAuth client ID* → *Web application* → authorized redirect URI
   `<PUBLIC_BASE_URL>/api/integrations/google/oauth/callback` (for example `https://seenmesh.example.com/api/integrations/google/oauth/callback`).
4. For Google sign-in, also register `<PUBLIC_BASE_URL>/api/auth/google/callback`.
5. Set `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in `.env`, then run `docker compose up -d`.

Under **Integrations → Website data sources**, connect Google Search Console for search performance or Google Analytics 4 for visits and conversions. Each service requests its own read-only permission and can be connected, checked, or removed independently. In each brand’s **Settings → Website data sources**, select the GA4 property and Search Console property for its website. Connecting a login leaves existing selections unchanged. The Brands page highlights configured services and flags missing or outdated Google selections based on the last connection check and cached properties.

## Bing Webmaster Tools

In Bing Webmaster Tools, open **Settings → API Access → OAuth Client**. Register Seenmesh with the exact redirect URI shown on its Bing connection card, `<PUBLIC_BASE_URL>/api/integrations/bing/oauth/callback`.
Set `BING_OAUTH_CLIENT_ID` and `BING_OAUTH_CLIENT_SECRET` in `.env`, then run `docker compose up -d`.
Use **New Connect** for read-only OAuth access. In the brand’s **Settings → Website data sources**, choose a verified Bing site. Each option shows its connection ID. Use Reload properties to refresh the cached list. Seenmesh encrypts the OAuth tokens and refreshes access automatically. [Microsoft’s Bing Webmaster OAuth guide](https://learn.microsoft.com/en-us/bingwebmaster/oauth2)

## Upgrading an existing deployment

[Back up your current installation](BACKUP_RESTORE.md) before updating. Keep the same Compose project, volumes, database name, database login, password and application secret.

Replace the old `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` settings with one `DATABASE_URL` in your private `.env`. Use the existing login, password and database in this format.

```dotenv
DATABASE_URL=postgresql+psycopg://seenmesh:replace-with-a-random-password@db:5432/seenmesh
```

The API, workers and migrations receive this URL unchanged. The database container reads the same URL to initialize a fresh volume. The internal hostname is `db` and the port is `5432`. Use a URL-safe password, such as a randomly generated hex string.

The default project, database and login are each `seenmesh`. Check `docker compose ls` and `docker volume ls` before starting. If the installation uses a different project name, retain its `COMPOSE_PROJECT_NAME`. Changing the project selects different volumes. PostgreSQL reads initialization credentials only when creating a new data directory. Migrate the actual database, role and artifact data before switching names or passwords.

Rename `ADMIN_EMAIL` and `ADMIN_PASSWORD` to `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` if the initial administrator still needs to be created. Rename `SMTP_USER` to `SMTP_USERNAME` and keep `SMTP_PASSWORD`. Rebuild the images after updating the settings.

When upgrading from minute-only schedules, the migration maps daily to every day and weekly to Monday, preserving the time of day and the enabled state. The default migration time zone is UTC. To convert in a specific zone, pass the Alembic argument before upgrading, for example `alembic -x schedule_timezone=Asia/Dubai upgrade head`. Other existing intervals are unchanged. Fixed account schedules retain their presets. Flexible schedules respect the highest rate configured for each task.

## Deleting and restoring brands

Account admins and brand owners can delete a brand from Settings or select several on the Brands page.
Select **Recently deleted** next to **Add** on the Brands page to review and restore deleted brands.
Each brand can be restored for **7 days**. The list shows the deadline in
your profile time zone or the device default. A deleted brand releases its monitoring slot immediately. Restoring brings reports
back even when the plan is full. In that case, monitoring stays paused until a slot opens.

Deletion cancels queued work, requests cancellation of running work and blocks new jobs. An external request
already in progress may finish. Restoring a brand resumes its enabled schedules at the next future run.
Missed runs and cancelled jobs are skipped. Previously disabled schedules stay disabled.

While a brand is recoverable, its remaining raw files are exempt from routine cleanup. The general worker
checks every 15 minutes for expired brands and removes their records and files once running jobs have stopped.
The account's usage history and separately retained backups follow their own retention rules.

## Raw file retention

The general worker runs cleanup daily at **00:30 UTC** in self-hosted installations and for each active
Cloud workspace. It uses the collection timestamps in PostgreSQL, so moving a volume does not reset the clock.

| Raw file | Retention |
| --- | --- |
| Google Analytics 4 and Google Search Console responses | 7 days |
| Website crawl results | 30 days |
| AI answers and brand mention responses | 90 days |
| Watched page HTML | Latest two observation times per brand and URL, including ties |

Cleanup skips queued and running jobs, shared files with a retained reference, unregistered files and
other artifact types. Reports, observations, usage entries and artifact metadata stay in PostgreSQL.
The worker records removal in `raw_artifacts.meta.payload_deleted_at`. Backups have their own retention.

Preview the next cleanup from the installation's Compose directory. Add `--apply` to run it immediately.

```bash
docker compose exec -T worker python -m app.services.artifact_retention
```

## Shared deployments

A standalone installation needs no external directory or account policy. See [development and shared deployments](DEVELOPMENT.md#multi-account-directory-deployments) for the optional directory, hosted login and usage limits.
