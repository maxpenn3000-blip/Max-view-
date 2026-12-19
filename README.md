# TraderView

Personal multi-market trading terminal: forex, stocks, ETFs, futures, commodities, indices
and crypto. Analysis and **paper trading only**: no live-broker code exists in this codebase.

**Status:** Milestone 5 complete:
- **Heatmap** of all 66 instruments with 7 colour metrics.
- **Screener** over daily metrics and recent 15m/30m/4h detections.
- **News** from official Fed/EIA feeds, plus Alpaca News with your keys.
- **Cross-market confirmation engine**, independent of the TA engine and audited.
- **Tug-of-War view**: an alternative to candlesticks on the same live stream.

Earlier milestones provide charts, server-computed indicators and explained pattern detections.
None of it is a trading signal. Crypto works with no keys (Coinbase, Kraken fallback); forex,
US stocks/ETFs and FRED indices activate when you add free keys to `.env`.
See [docs/STATUS.md](docs/STATUS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Tug-of-War view](docs/screenshots/m5-06-tug-of-war.png)

![Heatmap](docs/screenshots/m5-01-heatmap.png)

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
  ta/          pure, deterministic TA engine: indicators + pattern detectors + daily snapshot metrics
  intel/       pure confirmation engine: relationship graph, return statistics (never imports ta/)
  news/        news adapters: official RSS (Fed, EIA), Alpaca News
  services/    scanner (snapshots), confirmation runs, news polling, detection audit
  api/         FastAPI routes (auth, system, market, candles, analysis, intel, news, alerts, layouts, WebSocket)
  worker/      heartbeat, commands, live quotes + alerts, snapshot scanner, news poller
  execution/   paper-only constant; reachable only via risk/
  risk/ journal/   Milestone 6 (boundaries already enforced)
frontend/src/  React + TypeScript (Vite); charts/ uses Lightweight Charts 5.4 (Apache-2.0, attribution shown);
               heatmap/ screener/ tug/ hold the pure logic behind those views
```
