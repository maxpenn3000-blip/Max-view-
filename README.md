# TraderView

Personal multi-market trading terminal: forex, stocks, ETFs, futures, commodities, indices
and crypto. Analysis and **paper trading only**: no live-broker code exists in this codebase.

**Status:** Milestone 4 (technical analysis & drawing tools) complete. Charts show
server-computed indicators (MA, RSI, MACD, ATR, relative volume) and explained, auditable
pattern detections (BOS/CHoCH, order blocks, FVGs, sweeps, equal highs/lows, S/R, Fibonacci,
opening-range breakouts, volume spikes). These are pattern detection, **not trading
signals**. Crypto works with no keys (Coinbase, Kraken fallback); forex, US stocks/ETFs and
FRED indices activate when you add free keys to `.env`.
See [docs/STATUS.md](docs/STATUS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Analysis](docs/screenshots/m4-01-analysis-btc-15m.png)

## Run it (Docker)

```bash
./scripts/init-env.sh          # creates .env: random secrets + your owner password
docker compose up --build      # db (TimescaleDB), redis, api, worker, web
open http://127.0.0.1:8080
```

Everything binds to `127.0.0.1`. Market-data keys go in `.env` (server-side only).

## Develop without Docker

```bash
# backend (needs PostgreSQL 16 and Redis 7 running locally)
cd backend && python -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp ../.env.example .env   # set TV_DATABASE_URL, TV_REDIS_URL, TV_SECRET_KEY, TV_OWNER_PASSWORD_HASH
.venv/bin/alembic upgrade head && .venv/bin/python -m app.catalog.sync
.venv/bin/uvicorn app.main:create_app --factory --reload      # API on :8000
.venv/bin/python -m app.worker.main                          # worker
# frontend
cd frontend && npm install && npm run dev                     # http://localhost:5173
```

## Tests

```bash
cd backend && .venv/bin/pytest                    # unit tests
TEST_DATABASE_URL=postgresql+asyncpg://… TEST_REDIS_URL=redis://… .venv/bin/pytest   # + integration
.venv/bin/ruff check app tests && .venv/bin/lint-imports    # lint + architecture boundaries
cd frontend && npm test && npm run typecheck
TV_LIVE_TESTS=1 TEST_DATABASE_URL=… TEST_REDIS_URL=… .venv/bin/pytest -k live   # real Coinbase/Kraken
TV_URL=http://127.0.0.1:8080 TV_PASSWORD=… npm run e2e      # browser checks + screenshots (uses live crypto data)
./scripts/check-bundle-secrets.sh                           # after npm run build
```

## Layout

```
backend/app/
  domain/      asset classes, timeframes, provenance-carrying Candle/Quote
  marketdata/  provider contract, adapters (Coinbase, Kraken, OANDA, Alpaca, FRED), registry,
               candle service (cache, failover, aggregation), rate limiting, reconnect
  catalog/     instruments for all 7 asset classes + coverage reporting
  persistence/ SQLAlchemy models; migrations/ holds Alembic
  alerts/      pure price-alert crossing rules
  ta/          pure, deterministic TA engine: indicators + pattern detectors (no I/O)
  api/         FastAPI routes (auth, system, market, candles, analysis, alerts, layouts, WebSocket)
  worker/      heartbeat, commands, live quote hub + alert evaluation
  execution/   paper-only constant; reachable only via risk/
  risk/ ta/ intel/ news/ journal/   later milestones (boundaries already enforced)
frontend/src/  React + TypeScript (Vite); charts/ uses Lightweight Charts 5.4 (Apache-2.0, attribution shown)
```
