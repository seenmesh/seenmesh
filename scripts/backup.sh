#!/usr/bin/env bash
# Usage: ./scripts/backup.sh [backup_dir]
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
DIR="${1:-backups}"; TS="$(date +%Y%m%d-%H%M%S)"; KEEP="${BACKUP_KEEP:-14}"
mkdir -p "$DIR"
[[ -r .env ]] || { echo 'Missing the private .env file' >&2; exit 1; }

# Read the actual database login inside the container. Never execute .env as shell code.
echo "[backup] database -> $DIR/db-$TS.dump"
docker compose exec -T db /bin/sh /usr/local/bin/seenmesh-postgres.sh backup > "$DIR/db-$TS.dump"
docker compose exec -T db pg_restore --list < "$DIR/db-$TS.dump" > /dev/null

echo "[backup] artifacts volume -> $DIR/artifacts-$TS.tgz"
docker compose exec -T api tar czf - -C /data/artifacts . > "$DIR/artifacts-$TS.tgz"
tar -tzf "$DIR/artifacts-$TS.tgz" > /dev/null

install -m 600 .env "$DIR/env-$TS"

echo "[backup] pruning backups older than $KEEP days"
find "$DIR" -name 'db-*.dump' -mtime "+$KEEP" -delete 2>/dev/null || true
find "$DIR" -name 'artifacts-*.tgz' -mtime "+$KEEP" -delete 2>/dev/null || true
find "$DIR" -name 'env-*' -mtime "+$KEEP" -delete 2>/dev/null || true
echo "[backup] done: $DIR/db-$TS.dump"
