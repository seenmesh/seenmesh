# SeenMesh — AI Customer Acquisition Intelligence Platform

SeenMesh helps a business acquire more customers by improving **organic search visibility**, **AI search visibility**,
**brand presence** and **competitive positioning**. It continuously runs the loop
**Monitor → Analyze → Identify Opportunities → Recommend Actions → Measure Results**.

Local-first and on-prem ready: one `docker compose up`, your own API keys, no cloud backend.

## What is in the box

**Sign in.** Set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in `.env` to create the first administrator. These values only apply while the initial account has no owner. Remove them after the first successful sign-in. The admin
adds people under **Team** (email + temporary password), chooses which brands each person can see, and assigns
checklist items to them. Members only see the brands they belong to; viewers are read-only. `APP_AUTH_TOKEN` keeps
working for scripts and automation.

Optional public password registration is controlled by `PUBLIC_SIGNUP_ENABLED` (default `false`). When enabled, visitors can use `/signup` to create their own personal account. Users enter a full name, email address and password. Standalone Core allows immediate access and team invitations without email verification. Confirm the intended recipient independently before granting access. Linking Google from Profile is optional. Admin-provisioned logins and existing Google identities keep their existing access.

**Choose a brand.** The home page (`/`) lists your brands, or offers **Add brand** when empty. The sidebar links directly to **Team** and **Account settings**. Account administrators also see **Integrations** for website data sources. Team assigns each person a separate Admin, Editor or Viewer
role for each brand; brand Admin manages that brand's members, while account administrators have access to all brands.
Selecting a brand opens `/brand/<brand-slug>/overview`. All brand pages keep that slug in their URL. The SeenMesh logo and the
Home icon beside it both return to the brand list.
Upload an optional brand logo during creation or under **Settings → Brand**. PNG, JPG and WebP images up to 2 MB are
supported. Logos are resized for display, stored in the database and shown on the brand cards; remove a logo to return
to the brand initial.

**Start on the Growth Plan page.** It turns everything collected below into one checklist: *Business basics* (closed-loop
self-check, company email, logo, trust pages, directory listings, Google Business Profile), *Fix once* (website and content fixes, with the exact pages listed) and *Keep doing* (weekly article, video, community replies, backlink outreach, monthly
competitor review) — each with concrete suggestions taken from your own data: article topics from your Search Console
queries, video scripts, threads to join, sites AI assistants cite that you should be mentioned on. Fixed items disappear
automatically once the next audit confirms them; routines come back when they are due again.

**Growth initiatives** in the plan cover larger programs: a blog/topic hub, an expert-reviewed Q&A library,
and sitemap/internal-link discovery. Refresh the plan to seed them from the brand's available search topics and target
keywords. Each initiative includes phased steps, completion criteria and measurement guidance. Run the AI analyst
from **Run jobs** to personalize an open initiative; its refinements survive plan refreshes, and completed/skipped
initiatives stay closed. With sparse data, these are explicitly proposed pilots, not verified defects or promised gains.
The Q&A guidance follows [Google's AI search guidance](https://developers.google.com/search/docs/appearance/ai-features):
useful, accessible content and normal SEO practices, without promising AI citations from a particular format or markup.

| Module | What it does | Engines / sources |
|---|---|---|
| SEO Intelligence | Crawl + technical/SEO audit, page scores, broken links, redirects, duplicate metadata, historical snapshots and change detection; Lighthouse lab + CrUX field performance; first-party search performance | SiteOne Crawler (bundled), PageSpeed Insights (Lighthouse), Chrome UX Report API, Google Search Console API |
| AI Search Visibility (GEO) | Prompt collections by intent/topic/locale, repeated sampling per provider, brand/competitor mention extraction, positions, cited sources, grounded vs non-grounded, trends over runs | OpenAI (Responses API + web search), Google Gemini (+ Google Search grounding), Perplexity, any OpenAI-compatible API, OpenRouter |
| Brand & Competitor Intelligence | Brand/competitor mentions with sentiment, topics and customer-intent detection; competitor pricing/feature page change detection | Hacker News (Algolia API), Bluesky public API, RSS/Atom feeds, SSRF-safe page fetcher |
| Growth Opportunity Intelligence | Evidence-backed opportunities from all modules with a transparent score (impact × confidence × effort factor), status + history, an AI analyst with tool calling that can only cite real records | Rule engine + one central AI analysis service |
| Content studio | Writes the article, social post or short-video script for a checklist topic, grounded in your own search and competitor data. Returns captions (SRT), shot list, hashtags and metadata | Your configured AI provider including OpenRouter |
| Brand scorecard | Three 0–100 indices — Brand Influence 品牌影响力, Brand Competitiveness 品牌竞争力, Monetization Readiness 变现能力 — plus an annualised revenue model and indicative valuation range. Every component shows its raw value, source and formula; an index with less than half its data is withheld rather than guessed | All collected data |
| Autonomy | New brands seed daily/weekly schedules and crawl on first domain, so collection runs without anyone remembering to click. Weekly digest and failure alerts push to members (in-app always, email when SMTP is set) | APScheduler + SMTP |
| Team | Accounts, per-brand membership (owner/editor/viewer) and checklist assignment | — |
| Growth Plan | Add tasks, see which results SeenMesh can verify automatically, and record results for manual tasks. Landing page analytics and CSV import are available in Overview. | Search Console, Google Analytics 4, CSV import |

SeenMesh keeps normalized records and their provenance, including the provider, model version, locale, request
configuration, timestamp and measurement type. [Raw files have a separate retention schedule](#raw-file-retention).

## Upgrading an existing deployment

[Back up your current installation](docs/BACKUP_RESTORE.md) before updating. Keep the same Compose project, volumes, database name, database login, password and application secret.

Replace the old `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` settings with one `DATABASE_URL` in your private `.env`. Use the existing login, password and database in this format.

```dotenv
DATABASE_URL=postgresql+psycopg://seenmesh:replace-with-a-random-password@db:5432/seenmesh
```

The API, workers and migrations receive this URL unchanged. The database container reads the same URL to initialize a fresh volume. The internal hostname is `db` and the port is `5432`. Use a URL-safe password, such as a randomly generated hex string.

The default project, database and login are each `seenmesh`. Check `docker compose ls` and `docker volume ls` before starting. If the installation uses a different project name, retain its `COMPOSE_PROJECT_NAME`. Changing the project selects different volumes. PostgreSQL reads initialization credentials only when creating a new data directory. Migrate the actual database, role and artifact data before switching names or passwords.

Rename `ADMIN_EMAIL` and `ADMIN_PASSWORD` to `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` if the initial administrator still needs to be created. Rename `SMTP_USER` to `SMTP_USERNAME` and keep `SMTP_PASSWORD`. Rebuild the images after updating the settings.

## Quick start

Use Docker Engine 24+ with Compose v2. The SiteOne crawler is bundled in the crawler image. Run these commands only for a fresh installation.

```bash
install -m 600 .env.example .env
# generate secrets
sed -i "s/replace-with-a-random-password/$(openssl rand -hex 32)/" .env
sed -i "s/^APP_SECRET_KEY=.*/APP_SECRET_KEY=$(openssl rand -hex 32)/" .env
sed -i "s/^APP_AUTH_TOKEN=.*/APP_AUTH_TOKEN=$(openssl rand -hex 24)/" .env
# if you expose it through a tunnel, set the public URL (used for Google OAuth redirects)
# PUBLIC_BASE_URL=https://seenmesh.example.com

docker compose up -d --build
```

Open <http://localhost:8888> (or your tunnel hostname) and sign in with your bootstrap administrator credentials if configured, or the `APP_AUTH_TOKEN` value for an installation without users.
Only port **8888** is published (Caddy serves the UI and proxies `/api`). PostgreSQL and the API are internal.

### Multi-account directory deployments

Core also provides a multi-tenant account directory for shared deployments. In this mode core serves the registration, login, session, profile and account-switching routes. It keeps the directory login IDs and session format. Workspace UUIDs derive from the account UUID and directory user ID, so a domain change leaves them intact. Older domain-based UUIDs need a one-time migration to retain their user-specific associations.

Use three connection URLs for a dedicated shared database. Store the administrator URL in `MIGRATION_DATABASE_URL`, the tenant-scoped `seenmesh_runtime` URL in `DATABASE_URL` and the account directory URL in `DIRECTORY_DATABASE_URL`. The directory connection uses libpq format, for example `postgresql://seenmesh_directory:replace-with-a-random-password@db:5432/seenmesh`.

1. For migrations, map `MIGRATION_DATABASE_URL` to the process's `DATABASE_URL` and the tenant login to `RUNTIME_DATABASE_URL`. Pass `DIRECTORY_DATABASE_URL` unchanged. Run Alembic, then `python -m app.identity.tenancy` to configure the restricted roles.
2. Run `python -m app.identity.database` with `DIRECTORY_DATABASE_URL` to install the account directory.
3. Start the API with `IDENTITY_MODE=directory`, `SHARED_CLOUD=true`, the public `CLOUD_ISSUER` URL, the tenant-scoped `DATABASE_URL` and `DIRECTORY_DATABASE_URL`. Give workers only the tenant-scoped database URL. Serve dashboard assets on the same origin.

For directory mode, build the frontend with `VITE_SEENMESH_EDITION=cloud` (or pass `--build-arg VITE_SEENMESH_EDITION=cloud` when building its Dockerfile). Serve the SPA at `/` and its brand and account routes. Proxy the authentication, personal profile, and legacy `/dashboard` routes to the API. The account switcher saves its selection per login user, and each tab binds product requests to the account it displays.

### One-click "Connect with Google" (one-time setup)

Google only issues tokens to a registered OAuth client, so create one per deployment (about five minutes):

1. Google Cloud Console → *APIs & Services* → enable **Google Search Console API**, **Google Analytics Data API** and
   **Google Analytics Admin API**.
2. *OAuth consent screen* → add your Google account as a test user (or publish it for your Workspace).
3. *Credentials* → *Create OAuth client ID* → *Web application* → authorized redirect URI
   `<PUBLIC_BASE_URL>/api/integrations/google/oauth/callback` (for example `https://seenmesh.example.com/api/integrations/google/oauth/callback`).
4. Put the client ID and secret into `.env` as `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET`, then `docker compose up -d`.

Under **Integrations → Website data sources**, connect Google Search Console for search performance or Google Analytics 4 for visits and conversions. Each service requests its own read-only permission and can be connected, checked, or removed independently. In each brand’s **Settings → Website data sources**, select the GA4 property and Search Console property for its website. Connecting a login leaves existing selections unchanged. The Brands page highlights configured services and flags missing or outdated Google selections based on the last connection check and cached properties.

### Bing Webmaster Tools OAuth

In Bing Webmaster Tools, open **Settings → API Access → OAuth Client**. Register SeenMesh with the exact redirect URI shown on its Bing connection card, `<PUBLIC_BASE_URL>/api/integrations/bing/oauth/callback`.
Set `BING_OAUTH_CLIENT_ID` and `BING_OAUTH_CLIENT_SECRET` in `.env`, then run `docker compose up -d`.
Use **New Connect** for read-only OAuth access. In the brand’s **Settings → Website data sources**, choose a verified Bing site. Each option shows its connection ID. Use Reload properties to refresh the cached list. SeenMesh encrypts the OAuth tokens and refreshes access automatically. [Microsoft’s Bing Webmaster OAuth guide](https://learn.microsoft.com/en-us/bingwebmaster/oauth2)

### Cloudflare tunnel

Point the tunnel at `http://localhost:8888`. Keep `APP_AUTH_TOKEN` set (the UI/API require it) and consider Cloudflare Access
in front of the hostname. Set `PUBLIC_BASE_URL` to the public hostname so the Google OAuth redirect URI is correct.

### First run checklist

1. **Create a brand** (brand name, aliases, website). Hirelala/MockReal or any site — nothing is hardcoded.
2. Set deployment keys in `core/.env` and run `docker compose up -d` from `core/`.
   * Users with the database role `admin` can check **System settings → Data providers** for each variable. Account ownership alone does not grant access. A check beside a variable indicates presence. Use **Test connection** to check a key and see its diagnostics.
   * Use **Integrations → Website data sources** for Google and Bing OAuth. Select properties in **Settings → Website data sources** for each brand.
   * Use **System settings → AI models** to select models. Under **AI visibility sources**, enable search for each supported model. Visibility checks use the model’s default temperature. The one-brand estimate uses editable example counts. A brand’s Run dialog uses its active prompts and actual sample counts. With a SerpApi key configured, choose **Add source → SerpApi** to monitor Google AI Overview, Google AI Mode, Google Gemini or Bing Copilot. Select each service once and save. Removing a row stops monitoring that service after you save. Use the gear beside a provider in **System settings → Data providers** for RSS article limits, crawl settings and other non-secret options.
   * In each brand’s **Settings → Brand monitoring**, enter RSS or Atom URLs one per line. Account admins can import previous account feeds and review them before saving. Optionally enable Google News to search the current brand, competitors and aliases on each run. With no URLs and Google News off, monitoring skips RSS.
3. **SEO Intelligence** → *Run crawl & audit*, *Run Lighthouse*; set the Search Console property and *Sync Search Console*.
4. **AI Search Visibility** → add prompts and choose their intent, topic and locale. Each prompt defaults to one sample per source per run. Set 1–10 samples per prompt as needed. Overview and Visibility show four-week averages alongside the latest run details.
5. **Competitors** → add competitors (names, aliases, website, pricing URLs to watch) → *Check watched pages now*.
6. **Brand Intelligence** → *Collect mentions now*.
7. **Growth Plan** → open a task to see its result mode. The scheduler verifies supported fixes from collected evidence. Tasks with target pages or keywords can also show before-and-after metrics once their completion date is known. For manual tasks, mark the work done and record a result note. Use **Only mine** to see tasks assigned to you, or filter by category before exporting tasks as CSV.

   Open **Activity** to see when work was recorded, corrected, or undone, including work on deleted tasks. Under **Overview → Scorecard**, choose **Explain changes** on an index to compare a saved date with the previous snapshot. Component changes explain how the score moved. Related tasks and measurements on their targets can suggest which work helped, including when several tasks overlapped. Component comparisons begin once two snapshots contain component data.
8. **Overview** → open *Landing page analytics* to review or import website analytics.
9. In **Run jobs**, click a frequency to edit it. Choose days from Monday through Sunday, then **Save**. Daily selects all seven days. Weekly defaults to Monday. Use **Run count** for evenly spaced repeats such as twice a day or five times per calendar month. **Pause** stops future runs and keeps the selection. Checkboxes only select jobs to run now. Owners and admins can edit schedules per website or for the whole brand. **Jobs → Monitoring settings** lists the next run times.

## Verify the deployment

```bash
docker compose ps                                     # db, api, worker, web healthy; migrate exited 0
curl -s http://localhost:8888/api/health              # {"status":"ok"}
curl -s http://localhost:8888/api/meta                # auth_required: true when APP_AUTH_TOKEN is set
TOKEN=$(grep ^APP_AUTH_TOKEN .env | cut -d= -f2)
curl -s -H "X-Auth-Token: $TOKEN" http://localhost:8888/api/health/worker   # worker_seen_recently after the first job
docker compose logs -f worker                         # structured JSON logs, no credentials
```

API docs (OpenAPI): <http://localhost:8888/api/docs> (send the token as `X-Auth-Token`).

### Run the tests

```bash
# backend unit tests (no database needed) — runs inside the built image
docker compose build migrate
docker run --rm -v "$PWD/backend:/app" -w /app \
  -e APP_SECRET_KEY=test-secret-key-0123456789abcdef0123456789abcdef \
  -e DATABASE_URL=postgresql+psycopg://x:y@localhost/z \
  seenmesh-backend python -m pytest -q -p no:cacheprovider

# queue integration tests against the running database
docker compose exec -e RUN_DB_TESTS=1 api python -m pytest -q -p no:cacheprovider tests/test_queue_integration.py

# frontend type check / build
cd frontend && npm ci && npm run typecheck && npm run build

# Playwright smoke test against a running stack
cd frontend && npx playwright install chromium && E2E_TOKEN=$TOKEN npm run test:e2e
```

## Configuration

Set API keys only in `core/.env` (see [example](.env.example)). They are shared by accounts on this installation. For example, `SERPAPI_API_KEY=first,second` rotates keys when adapters are created within each process. Spaces, empty entries and duplicate keys are ignored. Interchangeable API keys retry on HTTP 429. For paired credentials such as DataForSEO login and password, list the matching values in the same order. Incomplete pairs are skipped and requests never retry as a different user. Use one trusted endpoint for `OPENAI_COMPATIBLE_BASE_URL`.

### Installation settings

Core and Cloud use the same system provider and model catalog tables in their own databases. A Core installation administrator or Cloud Admin operator can change the settings for all accounts. Saved choices apply to subsequent work. Website logins, brand feeds, schedules, job history and usage stay with their original accounts. Credentials and endpoint addresses come from the deployment environment.

Upgrading leaves old account provider records in place for history. The new tables start empty so a customer’s settings cannot silently become system defaults. For a reviewed single-owner installation, run \`python -m app.services.import_system_providers --expected N\` in the migration environment after upgrading. Replace N with the number of reviewed standard configurations. The import validates a limited set of known adapters and excludes website logins and custom sources. Add \`--apply\` to import once. Review enabled schedules first because more accounts can now use paid services.

In **Data providers**, key and pair numbers follow the original comma positions, including gaps. Incomplete and duplicate entries are marked. Each manual test checks only the selected credential and may use provider quota or incur charges. The result shows the service, time, duration and troubleshooting hints. Hover over or focus a saved status to review the result without calling the provider again. Results are shared across deployment admins and reset when credentials or endpoints change. Credential values and raw provider responses stay out of the report.

Before upgrading, set deployment-owned keys for any integrations previously using saved keys. Old key records are ignored and retained for rollback. Keep `APP_SECRET_KEY` unchanged so encrypted account grants remain usable. After changes, run `docker compose up -d` to recreate affected services. Recheck status and run a small job to verify access.

| Variable | Purpose |
|---|---|
| `APP_SECRET_KEY` | Master key for credential encryption (≥ 32 random chars) |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | Optional Cloudflare Turnstile keys for browser sign-in and registration. Configure both keys for the hostname in `PUBLIC_BASE_URL` or leave both blank. API clients can continue to use their access tokens directly. |
| `APP_AUTH_TOKEN` | Shared access token for UI/API (empty = no auth; only for isolated LAN use) |
| `PUBLIC_BASE_URL` | Public URL, used for the Google OAuth redirect URI `…/api/integrations/google/oauth/callback` (register it on the OAuth client) |
| `WEB_PORT` | Host port for the UI (default 8888) |
| `WORKER_CONCURRENCY` | Parallel jobs per worker container |
| `CRAWL_MAX_URLS_DEFAULT`, `CRAWL_USER_AGENT` | Crawler defaults |

## Account usage and optional limits

The authenticated `GET /api/usage/account` endpoint reports usage across the selected account. By default it shows the current UTC calendar month. Standalone installations need no plan, payment service or external account policy. Per-brand AI token budgets remain available under Settings.

A deployment can provision an `account_policies` row for an account. It supplies an enabled flag, an inclusive `starts_at`, an exclusive `ends_at` and a limits object. The numeric fields are `brands`, `jobs`, `concurrent_jobs`, `checks`, `ai_calls`, `provider_requests`, `crawl_urls`, `max_crawl_urls` and `storage_bytes`. The `schedule_intervals` object maps task names to allowed intervals in minutes. The `auto_start_tasks` array selects enabled defaults for new brands. Installations that require limits on every account should provision the rows and set `REQUIRE_ACCOUNT_POLICY=true` for the API and all workers. Missing policies then block new work.

Use `app.services.policy.reserve` before dispatching metered external work. Reservations are committed independently under a PostgreSQL account and metric lock. Settle the actual amount or release undispatched work with `settle(0)`. Failed attempts and unsettled holds count toward the period. Job attempts are recorded in the same transaction as the queue claim. Account usage survives brand deletion. Raw data usage measures bytes written during the period.

Run `python -m pytest -q tests/test_account_policy.py` with `RUN_DB_TESTS=1` against a disposable, migrated PostgreSQL database to exercise concurrent admission, settlement, retries, downgrades and expiry.

## Operations

* **Backups / restore**: see [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md).
* **Architecture, data model, adapters**: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
* **AI visibility measurement methodology and caveats**: [docs/METHODOLOGY.md](docs/METHODOLOGY.md).
* **Roadmap, phase status and known limitations**: [docs/ROADMAP.md](docs/ROADMAP.md).
* Migrations run automatically on start (`migrate` service). To create a new migration after changing models:
  `docker compose run --rm -v "$PWD/backend:/app" -u root migrate alembic revision --autogenerate -m "describe change"`.

### Deleting and restoring brands

Account admins and brand owners can delete a brand from Settings or select several on the Brands page.
Select **Recently deleted** next to **Add** on the Brands page to review and restore deleted brands.
Each brand can be restored for **7 days**. The list shows the deadline in
the browser's time zone. A deleted brand releases its monitoring slot immediately. Restoring brings reports
back even when the plan is full. In that case, monitoring stays paused until a slot opens.

Deletion cancels queued work, requests cancellation of running work and blocks new jobs. An external request
already in progress may finish. Restoring a brand resumes its enabled schedules at the next future run.
Missed runs and cancelled jobs are skipped. Previously disabled schedules stay disabled.

While a brand is recoverable, its remaining raw files are exempt from routine cleanup. The general worker
checks every 15 minutes for expired brands and removes their records and files once running jobs have stopped.
The account's usage history and separately retained backups follow their own retention rules.

### Raw file retention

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

## Security notes

* Outbound fetches of user-supplied URLs (crawl targets, feeds, watched pages) go through an SSRF guard: http/https only,
  DNS resolved up-front, every address must be public (no loopback/private/link-local/CGNAT/metadata/IPv4-mapped), the
  connection is pinned to the validated IP (DNS-rebinding safe), redirects are re-validated hop by hop, size/time capped.
* The SiteOne crawler only receives URLs that passed the same validation and is restricted to the target domain.
* No public ports except the UI; database credentials never leave the compose network; logs redact secrets.
* Rate limiting on mutating API calls; input validation via Pydantic.

## License notes

SeenMesh bundles the [SiteOne Crawler](https://github.com/janreges/siteone-crawler) (MIT). Google, OpenAI, Perplexity, Bluesky
and Hacker News (Algolia) are accessed only through their official APIs with your own credentials and within their terms.

### Hosted workspace login

The private cloud Compose deployment runs one dashboard, API, database and worker pool across organizations. Browser login is delegated to SeenMesh Cloud. Its provisioner sets
`CLOUD_ISSUER`, `CLOUD_CLIENT_ID`, `CLOUD_CLIENT_SECRET`, and the HTTPS `PUBLIC_BASE_URL`.
The cloud organization owner administers the workspace. Other cloud members first open the
workspace, then a workspace admin assigns their brand roles in Team. Self-hosted installations
use the existing sign-in options when `CLOUD_CLIENT_ID` is empty.


### Schedule timing

Weekday schedules keep their local clock time in the displayed time zone. The scheduler skips missed slots after downtime or brand restoration. Count-based daily and weekly runs are evenly spaced. Monthly counts follow UTC calendar months, including February. The first partial month can have fewer runs. A single monthly run keeps the day of the month when possible and uses the last day of shorter months.

When upgrading from minute-only schedules, the migration maps daily to every day and weekly to Monday, preserving the time of day and the enabled state. The default migration time zone is UTC. To convert in a specific zone, pass the Alembic argument before upgrading, for example `alembic -x schedule_timezone=Asia/Dubai upgrade head`. Other existing intervals are unchanged. Fixed account schedules retain their presets. Flexible schedules respect the highest rate configured for each task.
