#!/bin/sh
# Adapt the single application URL to the official Postgres image's init variables.
# Only accept URLs for the bundled server. Never log the URL or password.
set -eu
invalid() {
    echo 'Expected DATABASE_URL for db:5432 with a username, URL-encoded password and database name' >&2
    exit 1
}
case ${DATABASE_URL:-} in
    postgresql+psycopg://*@db:5432/*) ;;
    *) invalid ;;
esac
auth=${DATABASE_URL#*://}
POSTGRES_DB=${auth#*@db:5432/}
auth=${auth%@db:5432/*}
POSTGRES_USER=${auth%%:*}
encoded=${auth#*:}
[ "$encoded" != "$auth" ] || invalid
for ident in "$POSTGRES_USER" "$POSTGRES_DB"; do
    case "$ident" in ''|*[!A-Za-z0-9_-]*) invalid ;; esac
done
case "$encoded" in
    ''|replace-with-*|*%00*|*%0[AaDd]*|*[!A-Za-z0-9._~%+-]*) invalid ;;
esac
# BusyBox printf in postgres:16-alpine handles hexadecimal escapes.
printf '%s\n' "$encoded" | grep -Eq '^([A-Za-z0-9._~+-]|%[A-Fa-f0-9]{2})+$' || invalid
POSTGRES_PASSWORD=$(printf '%b' "$(printf '%s' "$encoded" | sed 's/%/\\x/g')")
unset auth encoded DATABASE_URL
export POSTGRES_USER POSTGRES_DB POSTGRES_PASSWORD
case ${1:-postgres} in
    postgres) exec docker-entrypoint.sh "$@" ;;
    healthcheck) exec pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" ;;
    backup) exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB" ;;
    restore) exec pg_restore --exit-on-error --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB" ;;
    *) echo 'Unknown PostgreSQL action' >&2; exit 1 ;;
esac
