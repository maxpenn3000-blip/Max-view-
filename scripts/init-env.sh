#!/usr/bin/env bash
# Creates .env with random secrets and your owner password hash. Never commit .env.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then echo ".env already exists; leaving it unchanged."; exit 0; fi
rand() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
read -rsp "Choose an owner password (min 10 chars): " PW; echo
HASH=$(printf '%s\n' "$PW" | (cd backend && python3 -m app.core.security hash))
umask 077
cat > .env <<ENV
POSTGRES_PASSWORD=$(rand 24)
TV_ENV=production
TV_SECRET_KEY=$(rand 48)
TV_OWNER_PASSWORD_HASH=$HASH
# Free market-data keys (optional now; used from Milestone 3). Leave blank until you have them.
TV_OANDA_API_TOKEN=
TV_OANDA_ENVIRONMENT=practice
TV_ALPACA_KEY_ID=
TV_ALPACA_SECRET_KEY=
TV_FRED_API_KEY=
TV_EIA_API_KEY=
TV_FINNHUB_API_KEY=
# Paid providers: leave empty. They stay disabled until you explicitly approve them.
TV_MASSIVE_API_KEY=
TV_DATABENTO_API_KEY=
ENV
echo "Wrote .env (permissions 600). Start with: docker compose up --build"
