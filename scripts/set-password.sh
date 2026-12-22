#!/usr/bin/env bash
# Change the owner password. Updates the hash in .env (nothing else), then restart the api:
#   ./scripts/set-password.sh && docker compose up -d api
# Existing sessions stay valid until they expire; use Settings > "Sign out everywhere" (or
# rotate TV_SECRET_KEY) to end them at once.
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE=${ENV_FILE:-.env}
[ -f "$ENV_FILE" ] || { echo "no $ENV_FILE; run scripts/init-env.sh first" >&2; exit 1; }
if [ -t 0 ]; then
  read -rsp "New owner password (min 10 chars): " PW; echo
  read -rsp "Repeat: " PW2; echo
  [ "$PW" = "$PW2" ] || { echo "passwords differ" >&2; exit 1; }
else
  read -r PW
fi
HASH=$(printf '%s\n' "$PW" | (cd backend && python3 -m app.core.security hash))
umask 077
tmp=$(mktemp "$ENV_FILE.XXXX")
awk -v h="$HASH" 'BEGIN{done=0} /^TV_OWNER_PASSWORD_HASH=/{print "TV_OWNER_PASSWORD_HASH=" h; done=1; next} {print} END{if(!done) print "TV_OWNER_PASSWORD_HASH=" h}' "$ENV_FILE" > "$tmp"
mv "$tmp" "$ENV_FILE"
echo "Password hash updated in $ENV_FILE. Restart the api: docker compose up -d api"
