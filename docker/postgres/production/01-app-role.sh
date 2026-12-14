#!/usr/bin/env bash
# Runs once, when the production database volume is created. The app gets its own database user,
# which owns the app's database and nothing else. The administrator could read files on the server
# and start programs through SQL; a hole in the app must not hand that to an attacker.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -v password="$APP_DB_PASSWORD" -v user="$APP_DB_USER" -v db="$POSTGRES_DB" \
  -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE :"user" LOGIN PASSWORD :'password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE :"db" OWNER TO :"user";
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
SQL
