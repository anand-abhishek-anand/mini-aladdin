#!/usr/bin/env bash
# Is a production installation on THIS machine healthy?   bash scripts/smoke_test.sh
#
# For a fresh, empty installation: it registers an account and deletes that account's data by
# restoring an earlier backup. It refuses to run on a site that already has users.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1 # Git Bash on Windows must not translate paths inside containers

compose() { docker compose -f docker-compose.prod.yml --env-file .env.production "$@"; }
sql() { compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' <<< "$1"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
expect() { [ "$2" = "$3" ] && echo "ok: $1" || fail "$1: expected '$3', got '$2'"; }

# Certificate of Caddy's own authority: -k would also accept a broken certificate.
root=$(mktemp ./.smoke-XXXXXX) # relative: curl for Windows does not know /tmp
trap 'rm -f "$root"' EXIT
compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > "$root"
code() { curl -sS --cacert "$root" --ssl-revoke-best-effort -o /dev/null -w '%{http_code}' "$@"; }

expect "no users yet" "$(sql 'SELECT count(*) FROM users')" 0
expect "http is redirected" "$(curl -s -o /dev/null -w '%{http_code}' http://localhost/)" 308
expect "the page opens" "$(code https://localhost/)" 200
expect "the API is ready" "$(code https://localhost/api/v1/health/ready)" 200
expect "data needs a sign-in" "$(code https://localhost/api/v1/portfolios)" 401
expect "the app's database user is not an administrator" \
  "$(sql "SELECT rolsuper FROM pg_roles WHERE rolname = 'aladdin_app'")" f

compose exec -T backup bash /scripts/backup.sh now
backup=$(compose exec -T backup bash /scripts/backup.sh list | head -1 | cut -d' ' -f1)
expect "an account can be created" "$(code https://localhost/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"smoke@example.com","password":"a throwaway passphrase","full_name":"Smoke Test"}')" 201
expect "it is stored" "$(sql 'SELECT count(*) FROM users')" 1

compose stop backend worker mlflow
compose run --rm -T backup /scripts/restore.sh "$backup"
compose up -d --wait --wait-timeout 300
expect "the restored database is the earlier one" "$(sql 'SELECT count(*) FROM users')" 0
expect "the API is ready again" "$(code https://localhost/api/v1/health/ready)" 200
echo "All good."
