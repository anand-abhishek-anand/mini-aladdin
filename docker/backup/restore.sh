#!/usr/bin/env bash
# Put a backup back:   restore.sh <name from "backup.sh list">
#
# The backup is loaded into NEW databases first. Only when that worked completely do they take the
# place of the current ones, which are kept as <name>_before_<time>. So a damaged backup, or a
# wrong choice, loses nothing. Stop the app first (backend, worker, mlflow).
set -euo pipefail

name=${1:?usage: restore.sh <backup name>; see backup.sh list}
from="/backups/$name"
[ -d "$from" ] || { echo "No backup called $name" >&2; exit 1; }
(cd "$from" && sha256sum --check --quiet SHA256SUMS) || { echo "The backup is damaged" >&2; exit 1; }

sql() { psql -q -v ON_ERROR_STOP=1 -d postgres -Atc "$1"; }
stamp=$(date '+%Y%m%d_%H%M%S')
databases=("$APP_DATABASE")
[ -f "$from/mlflow.dump" ] && databases+=(mlflow)

for database in "${databases[@]}"; do
  users=$(sql "SELECT count(*) FROM pg_stat_activity WHERE datname='$database'")
  if [ "$users" != 0 ]; then
    echo "$database is in use. Stop the app first: docker compose stop backend worker mlflow" >&2
    exit 1
  fi
done

for database in "${databases[@]}"; do
  owner=$PGUSER; file="$from/mlflow.dump"
  if [ "$database" = "$APP_DATABASE" ]; then owner=$APP_USER; file="$from/app.dump"; fi
  sql "DROP DATABASE IF EXISTS \"${database}_restoring\""
  sql "CREATE DATABASE \"${database}_restoring\" OWNER \"$owner\""
  # Everything belongs to this installation's own user, whoever owned it where it was saved.
  pg_restore --exit-on-error --no-owner --no-privileges --role="$owner" \
    --dbname="${database}_restoring" "$file"
done

for database in "${databases[@]}"; do
  if [ "$(sql "SELECT 1 FROM pg_database WHERE datname='$database'")" = 1 ]; then
    sql "ALTER DATABASE \"$database\" RENAME TO \"${database}_before_$stamp\""
    echo "The previous $database is kept as ${database}_before_$stamp"
  fi
  sql "ALTER DATABASE \"${database}_restoring\" RENAME TO \"$database\""
done
tar -xzf "$from/artifacts.tar.gz" -C /mlartifacts   # model files have unique names: added, never replaced
echo "Restored $name. Start the app again."
