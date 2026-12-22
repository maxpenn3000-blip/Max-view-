#!/usr/bin/env bash
# Back up TraderView's database (paper account, orders, fills, risk audit, journal incl.
# screenshots, layouts, alerts, detection audit, cached candles) to ./backups.
#
#   ./scripts/backup.sh                 full backup
#   ./scripts/backup.sh --skip-candles  leave out the candle cache (re-fetchable from providers)
#   KEEP=30 ./scripts/backup.sh         keep the newest 30 backups (default 14)
#   BACKUP_DIR=/mnt/nas/tv ./scripts/backup.sh
#
# Redis holds only caches, live quotes and session revocations; it is not backed up.
# Backups contain your trading journal: store them somewhere private.
set -euo pipefail
cd "$(dirname "$0")/.."

BACKUP_DIR=${BACKUP_DIR:-backups}
KEEP=${KEEP:-14}
SKIP_CANDLES=0
for arg in "$@"; do
  case $arg in
    --skip-candles) SKIP_CANDLES=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="$BACKUP_DIR/traderview-$stamp.dump"
tmp="$out.partial"

excl=()
if [ "$SKIP_CANDLES" = 1 ]; then
  # candles is a TimescaleDB hypertable: its rows live in chunk tables
  excl=(--exclude-table-data=public.candles --exclude-table-data='_timescaledb_internal._hyper_*'
        --exclude-table-data=public.candle_fetches)
fi

umask 077
# Custom format: compressed, restorable table by table. Runs inside the db container, so
# the password never appears on a command line here.
# TimescaleDB's catalog always triggers pg_dump's "circular foreign-key" notice; Timescale
# documents it as harmless for full dumps. Only those exact lines are filtered.
docker compose exec -T db pg_dump -U traderview -d traderview -Fc --no-owner "${excl[@]}" \
  > "$tmp" 2> >(grep -vE 'circular foreign-key constraints on this table|detail: (hypertable|chunk|continuous_agg)$|hint: (You might not be able to restore the dump without|Consider using a full dump instead)' >&2)

# A dump that pg_restore can't list is not a backup.
if ! docker compose exec -T db pg_restore --list < "$tmp" > /dev/null; then
  echo "backup failed verification; partial file kept at $tmp" >&2
  exit 1
fi
mv "$tmp" "$out"
(cd "$BACKUP_DIR" && sha256sum "$(basename "$out")" > "$(basename "$out").sha256")

# Retention: newest $KEEP backups are kept.
mapfile -t old < <(ls -1t "$BACKUP_DIR"/traderview-*.dump 2>/dev/null | tail -n +"$((KEEP + 1))")
for f in "${old[@]}"; do rm -f -- "$f" "$f.sha256"; done

echo "backup written: $out ($(du -h "$out" | cut -f1))"
