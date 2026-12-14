#!/usr/bin/env bash
# Database backups. Runs in the "backup" container.
#
#   backup.sh loop      one backup a day, from 02:00. A laptop is usually off then, so the rule is
#                       "none today yet", not "at 02:00": it runs as soon as the machine is on.
#   backup.sh now       one backup, immediately
#   backup.sh list      what is stored
#   backup.sh healthy   exit 1 if the newest backup is older than two days
#
# A backup is a folder: app.dump (the app's database), mlflow.dump and artifacts.tar.gz (trained
# models), SHA256SUMS. It is NOT encrypted and holds every user's portfolio and documents.
set -euo pipefail

ROOT=/backups
KEEP_DAYS=${KEEP_DAYS:-7}
KEEP_WEEKS=${KEEP_WEEKS:-4}
NAME='20[0-9][0-9]-[0-1][0-9]-[0-3][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]'

say() { echo "$(date '+%F %T') $*"; }
stored() { find "$ROOT" -mindepth 1 -maxdepth 1 -type d -name "$NAME" -printf '%f\n' | sort -r; }

backup() {
  local name partial
  name=$(date '+%F_%H%M%S')
  partial="$ROOT/.partial-$name"
  rm -rf "$ROOT"/.partial-*
  mkdir -p "$partial"
  # One consistent picture of the moment it starts, while the app keeps working.
  pg_dump --format=custom --file="$partial/app.dump" "$APP_DATABASE"
  if [ "$(psql -d "$APP_DATABASE" -Atc "SELECT 1 FROM pg_database WHERE datname='mlflow'")" = 1 ]; then
    pg_dump --format=custom --file="$partial/mlflow.dump" mlflow
  fi
  tar -czf "$partial/artifacts.tar.gz" -C /mlartifacts .
  # A file that cannot be listed could not be restored either: find out today, not then.
  for dump in "$partial"/*.dump; do pg_restore --list "$dump" > /dev/null; done
  (cd "$partial" && sha256sum -- *.dump *.tar.gz > SHA256SUMS)
  sync
  mv "$partial" "$ROOT/$name"   # only a complete backup ever gets a real name
  say "backup $name ($(du -sh "$ROOT/$name" | cut -f1))"
  prune
}

# False until somebody has registered: an empty first backup would count as today's.
in_use() { [ "$(psql -d "$APP_DATABASE" -Atc "SELECT count(*) > 0 FROM users" 2> /dev/null)" = t ]; }

# Keep the newest backup of each of the last KEEP_DAYS days and KEEP_WEEKS weeks that have one.
# Counting backups, not age: after a month without use, the old ones are still all there is.
prune() {
  local name day week days=() weeks=() keep
  while read -r name; do
    day=${name%%_*}
    week=$(date -d "$day" '+%G-%V')
    keep=no
    if [[ " ${days[*]-} " != *" $day "* && ${#days[@]} -lt $KEEP_DAYS ]]; then days+=("$day"); keep=yes; fi
    if [[ " ${weeks[*]-} " != *" $week "* && ${#weeks[@]} -lt $KEEP_WEEKS ]]; then weeks+=("$week"); keep=yes; fi
    if [ "$keep" = no ]; then rm -rf "${ROOT:?}/$name"; say "removed old backup $name"; fi
  done < <(stored)
}

case "${1:-loop}" in
  now) backup ;;
  list) for name in $(stored); do echo "$name  $(du -sh "$ROOT/$name" | cut -f1)"; done ;;
  prune) prune ;;
  healthy) ! in_use || [ -n "$(find "$ROOT" -mindepth 1 -maxdepth 1 -type d -name "$NAME" -mtime -2 -print -quit)" ] ;;
  loop)
    while true; do
      newest=$(stored | head -1)
      if [[ "${newest%%_*}" != "$(date +%F)" && ( -z "$newest" || $(date +%-H) -ge 2 ) ]] && in_use; then
        backup || say "BACKUP FAILED; next try in 10 minutes"
      fi
      sleep 600 & wait $!
    done ;;
  *) echo "usage: backup.sh loop|now|list|healthy" >&2; exit 2 ;;
esac
