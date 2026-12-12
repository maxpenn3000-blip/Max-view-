#!/usr/bin/env bash
# Fails if the built frontend contains anything that looks like a credential or
# server-only setting. Run after `npm run build` (CI does this on every push).
set -euo pipefail
DIST="${1:-frontend/dist}"
[[ -d "$DIST" ]] || { echo "no build at $DIST"; exit 1; }
patterns='TV_[A-Z_]+|SECRET_KEY|PASSWORD_HASH|scrypt\$|postgres(ql)?(\+asyncpg)?://|redis://|api-fxpractice|api-fxtrade|APCA-API|Bearer [A-Za-z0-9]'
if grep -rEo "$patterns" "$DIST" ; then
  echo "FAIL: server-side identifiers found in the browser bundle"; exit 1
fi
if find "$DIST" -name '*.map' | grep -q .; then echo "FAIL: source maps shipped"; exit 1; fi
echo "OK: no credentials, connection strings or source maps in $DIST"
