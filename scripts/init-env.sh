#!/bin/sh
# Create a private .env from .env.example with generated secrets. Never overwrites an existing file.
#
#   scripts/init-env.sh [administrator-email]
#
# Run it from the directory that holds .env.example. Each replace-with-... placeholder gets its own random
# value, as do an empty APP_SECRET_KEY and ADMIN_SERVICE_TOKEN. With an email address, the first administrator
# gets a generated password, printed once at the end.
set -eu
template=.env.example
target=.env
[ -f "$template" ] || { echo "Run this from the directory that contains $template." >&2; exit 1; }
[ ! -e "$target" ] || { echo "Refusing to overwrite the existing $target." >&2; exit 1; }
command -v openssl >/dev/null 2>&1 || { echo "OpenSSL is required to generate secrets." >&2; exit 1; }

email=${1:-}
if [ -z "$email" ] && [ -t 0 ] && grep -q '^BOOTSTRAP_ADMIN_EMAIL=$' "$template"; then
    printf 'Email address for the first administrator: '
    read -r email
fi
case $email in
    *[!A-Za-z0-9@._+-]*) echo "Enter a plain email address." >&2; exit 1 ;;
    ''|?*@?*.?*) ;;
    *) echo "Enter a plain email address." >&2; exit 1 ;;
esac

secret() { openssl rand -hex "$1"; }
password=
umask 077
draft=$(mktemp "$target.XXXXXX")
trap 'rm -f "$draft"' EXIT
while IFS= read -r line || [ -n "$line" ]; do
    case $line in
        *replace-with-*) line=$(printf '%s\n' "$line" | sed "s/replace-with-[a-z-]*/$(secret 32)/") ;;
        APP_SECRET_KEY=|ADMIN_SERVICE_TOKEN=) line=$line$(secret 32) ;;
        BOOTSTRAP_ADMIN_EMAIL=) line=$line$email ;;
        BOOTSTRAP_ADMIN_PASSWORD=) if [ -n "$email" ]; then password=$(secret 16); line=$line$password; fi ;;
    esac
    printf '%s\n' "$line"
done < "$template" > "$draft"
# Create the file only if it still does not exist.
(set -C; cat "$draft" > "$target")

echo "Created $target with generated secrets. Keep it private and back it up."
if [ -n "$password" ]; then
    echo "First administrator: $email"
    echo "Password:            $password"
    echo "After your first sign-in, remove both BOOTSTRAP_ADMIN lines from $target."
fi
