<p align="center">
  <img src="docs/seenmesh-mark.png" width="88" height="88" alt="Seenmesh logo">
</p>

<h1 align="center">Seenmesh</h1>

<p align="center">Open-source, self-hostable platform for SEO, GEO and AEO, from visibility tracking to a measured growth plan.</p>

<p align="center">
  <a href="LICENSE"><img alt="License: Apache 2.0" src="https://img.shields.io/badge/License-Apache_2.0-16836b"></a>
  <a href="docker-compose.yml"><img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2563eb?logo=docker&amp;logoColor=white"></a>
  <a href="backend/pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776ab?logo=python&amp;logoColor=white"></a>
  <a href="frontend/package.json"><img alt="React and TypeScript" src="https://img.shields.io/badge/React-TypeScript-155e75?logo=react&amp;logoColor=white"></a>
</p>

## Quick start

For a dashboard-based installation on your own server, follow [Deploy with Coolify](docs/SELF_HOSTING.md#deploy-with-coolify). For a terminal installation with Docker Compose, follow the steps below.

You’ll need Git, OpenSSL and Docker with Compose v2. For a fresh installation on Linux or macOS, run the following commands.

```bash
git clone https://github.com/seenmesh/seenmesh.git &&
cd seenmesh && (
  set -C  # Keep any existing .env intact
  umask 077
  sed -e "s/replace-with-a-random-password/$(openssl rand -hex 32)/" \
      -e "s/^APP_SECRET_KEY=.*/APP_SECRET_KEY=$(openssl rand -hex 32)/" \
      .env.example > .env
)
```

Set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in `.env` for your first administrator. For local-only access, also set `WEB_PORT=127.0.0.1:8888`. Then start Seenmesh.

```bash
docker compose up -d --build
```

Open **[localhost:8888](http://localhost:8888)** and sign in. After your first successful sign-in, remove the two `BOOTSTRAP_ADMIN_*` entries from `.env` and run `docker compose up -d` again. Keep the database password and `APP_SECRET_KEY` safe for upgrades and restores.

For public access, use a dedicated HTTPS hostname behind a TLS reverse proxy. Caddy sends one year of HSTS with `includeSubDomains`. Check that all hosts below that hostname support HTTPS before going live.

## Run your first visibility check

1. Add a provider key such as `OPENAI_API_KEY`, `GEMINI_API_KEY` or `PERPLEXITY_API_KEY` to `.env` and run `docker compose up -d`. Provider requests may incur charges.
2. Open **System settings → AI models**. Under **AI visibility sources**, select **Add source**, choose a model and save.
3. In **Brands**, select **Add** and enter your brand and website. Open **GEO AI Visibility → Prompts** and add a question a customer might ask, such as “Which project management tools work well for a small design studio?”
4. Open **Run jobs** and run **AI visibility sampling**. In **GEO AI Visibility → Answers**, compare which brands appeared and which pages the answers cited.

## What you can track

| Question | Where to look |
| --- | --- |
| How often do AI answers mention my brand or a competitor? | **GEO AI Visibility** compares mentions across prompts, models and locales over time. |
| Which sites do those answers cite? | **Influencing sources** lists the domains and pages cited across your prompts. |
| Which pages need work? | **SEO Performance** combines crawl findings with search and page performance data. |
| What changed in my market? | **Brand Monitoring** collects mentions. **Competitors** tracks changes to pages you watch. |
| Did a change help? | **Growth Plan** links tasks to pages and keywords so you can compare results before and after a change. |

Visibility scores describe the answers you sampled. [How Seenmesh measures visibility](docs/METHODOLOGY.md) explains how to interpret them.

## Documentation

- [Using Seenmesh](docs/USAGE.md) covers brand setup, prompt sampling, schedules and team access.
- [Self-hosting](docs/SELF_HOSTING.md) covers configuration, integrations, troubleshooting and data retention.
- [Backup and restore](docs/BACKUP_RESTORE.md) explains how to protect your database, raw files and secrets.
- [Architecture](docs/ARCHITECTURE.md) and [development](docs/DEVELOPMENT.md) cover the services, adapters and tests.
- [Roadmap](docs/ROADMAP.md) lists planned work and known limitations.

## Upgrading an existing deployment

[Back up your installation](docs/BACKUP_RESTORE.md) and check the [upgrade instructions](docs/SELF_HOSTING.md#upgrading-an-existing-deployment) before rebuilding. Keep your existing `.env`, Compose project name and volumes.

## Acknowledgments

Seenmesh builds on these open-source projects.

- [SiteOne Crawler](https://github.com/janreges/siteone-crawler)
- [Marketing Skills](https://github.com/coreyhaines31/marketingskills)
- [Awesome Submitlist](https://github.com/alvinunreal/awesome-submitlist)
- [Model2Vec](https://github.com/MinishLab/model2vec)
- [potion-base-8M](https://huggingface.co/minishlab/potion-base-8M)
- [Trafilatura](https://github.com/adbar/trafilatura)
- [Lucide](https://github.com/lucide-icons/lucide)

## License

Seenmesh is licensed under [Apache 2.0](LICENSE).
