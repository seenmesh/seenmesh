# Backup and restore

Back up the PostgreSQL database, the artifacts volume and the private `.env` together. Keep the same `APP_SECRET_KEY` so the restored installation can read encrypted credentials.

## Backup

Run the backup from the running installation before changing its Compose project, credentials or configuration keys.

```bash
cd /path/to/seenmesh
./scripts/backup.sh
```

The script writes `backups/db-<timestamp>.dump`, `backups/artifacts-<timestamp>.tgz` and `backups/env-<timestamp>`. It reads the database login from the running database container and the artifacts from the API container. It checks the PostgreSQL dump catalog and the artifact archive. Schedule a daily backup with cron and copy the files securely off the host. The default local retention is 14 days. Online writes can occur between the database dump and the artifact archive.

## Restore

Use an isolated, empty destination. Check `docker compose ls` and `docker volume ls` before starting. Keep the source volumes until you have verified the restore. New installations use the `seenmesh` project and the `seenmesh_pgdata` and `seenmesh_artifacts` volumes.

Restore the private environment file before creating the database. For older backups, follow the [configuration key migration](../README.md#upgrading-an-existing-deployment). Set `DATABASE_URL` to the full destination URL, using the format `postgresql+psycopg://seenmesh:replace-with-a-random-password@db:5432/seenmesh`. Changing the URL alone cannot rename a role, reset its password or migrate an existing PostgreSQL volume.

```bash
TS=YYYYMMDD-HHMMSS
install -m 600 "backups/env-$TS" .env
# Review the destination project and settings in .env before continuing.
docker compose up -d --wait db
docker compose exec -T db /bin/sh /usr/local/bin/seenmesh-postgres.sh restore \
  < "backups/db-$TS.dump"
docker compose run --rm -T --no-deps --build --entrypoint tar crawler \
  -xzf - -C /data/artifacts < "backups/artifacts-$TS.tgz"
docker compose up -d --build --wait
```

The restore uses the role from `DATABASE_URL` as the owner of the restored objects. Check the health endpoint, sign in and verify existing brands and artifacts before retiring the original volumes.

## Upgrades

Back up the running installation first. After updating the code and private configuration, run `docker compose up -d --build --wait`. The `migrate` service applies Alembic migrations before the API and workers start.
