#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh, or test one without touching your data.
#
#   ./scripts/restore.sh --verify backups/traderview-20261222T190000Z.dump
#       restores into a scratch database, compares row counts with the live one, drops it
#   ./scripts/restore.sh --yes backups/traderview-20261222T190000Z.dump
#       REPLACES the live database with the backup (api and worker are stopped meanwhile)
#
# The backup must come from the same TimescaleDB major version (see docker-compose.yml).
set -euo pipefail
cd "$(dirname "$0")/.."

mode="" file=""
for arg in "$@"; do
  case $arg in
    --verify) mode=verify ;;
    --yes) mode=restore ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) file=$arg ;;
  esac
done
if [ -z "$mode" ] || [ -z "$file" ]; then sed -n '2,10p' "$0"; exit 2; fi
[ -f "$file" ] || { echo "no such file: $file" >&2; exit 2; }

if [ -f "$file.sha256" ]; then
  (cd "$(dirname "$file")" && sha256sum --quiet -c "$(basename "$file").sha256") \
    || { echo "checksum mismatch: $file is damaged" >&2; exit 1; }
else
  echo "warning: no checksum file next to $file" >&2
fi

psql() { docker compose exec -T db psql -U traderview -v ON_ERROR_STOP=1 -q "$@"; }

load_into() {  # $1 = database name (created fresh)
  psql -d postgres -c "DROP DATABASE IF EXISTS \"$1\" WITH (FORCE)" -c "CREATE DATABASE \"$1\""
  psql -d "$1" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()" > /dev/null
  # --exit-on-error: a partial restore must fail loudly, never look like success
  docker compose exec -T db pg_restore -U traderview -d "$1" --no-owner --exit-on-error < "$file"
  psql -d "$1" -c "SELECT timescaledb_post_restore()" > /dev/null
}

TABLES="paper_accounts paper_positions paper_orders paper_fills risk_events risk_settings lockouts
equity_snapshots journal_entries journal_images chart_layouts alerts detections confirmation_runs
audit_log instruments news_items candles"

counts() {  # $1 = database
  for t in $TABLES; do
    printf '%s %s\n' "$t" "$(psql -d "$1" -Atc "SELECT count(*) FROM $t")"
  done
}

if [ "$mode" = verify ]; then
  scratch=traderview_restore_check
  load_into "$scratch"
  rev=$(psql -d "$scratch" -Atc "SELECT version_num FROM alembic_version")
  echo "restored schema revision: $rev"
  diff <(counts "$scratch") <(counts traderview) > /tmp/tv-restore-diff.$$ || true
  counts "$scratch" | awk '{printf "  %-18s %s rows\n", $1, $2}'
  psql -d postgres -c "DROP DATABASE \"$scratch\" WITH (FORCE)"
  if [ -s /tmp/tv-restore-diff.$$ ]; then
    echo "note: row counts differ from the live database (expected if it changed since the backup):"
    cat /tmp/tv-restore-diff.$$
  fi
  rm -f /tmp/tv-restore-diff.$$
  echo "OK: backup restores cleanly"
  exit 0
fi

echo "Replacing the live database with $file"
docker compose stop api worker
trap 'docker compose start api worker > /dev/null' EXIT
load_into traderview_incoming
psql -d postgres -c "DROP DATABASE IF EXISTS traderview_previous WITH (FORCE)" \
     -c "ALTER DATABASE traderview RENAME TO traderview_previous" \
     -c "ALTER DATABASE traderview_incoming RENAME TO traderview"
echo "Restored. The previous database is kept as 'traderview_previous' until the next restore."
echo "Starting api (it applies any newer migrations) and worker..."
