# TraderView

Personal multi-market trading terminal: forex, stocks, ETFs, futures, commodities, indices
and crypto. Analysis and **paper trading only**: no live-broker code exists in this codebase.

**Status:** Milestone 6 complete:
- **Paper trading** on live quotes: market, limit, stop and stop-limit orders with SL/TP
  brackets (OCO), filled by the worker even with no browser open.
- **Backend risk engine**: risk per trade, daily-loss lockout, exposure caps and max
  positions. It is the only path to the paper broker, and every decision is in an
  append-only audit log.
- **Trade journal** with notes, tags, ratings, screenshots and performance statistics.
- Open positions are drawn on charts and feed the Tug-of-War levels.

Milestone 5 added heatmaps, the screener, news, the cross-market confirmation engine and the
Tug-of-War view. Earlier milestones provide charts, server-computed indicators and explained pattern detections.
None of it is a trading signal. Crypto works with no keys (Coinbase, Kraken fallback); forex,
US stocks/ETFs and FRED indices activate when you add free keys to `.env`.
See [docs/STATUS.md](docs/STATUS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Paper trading: ticket with every risk check](docs/screenshots/m6-01-paper-ticket.png)

![Trade journal](docs/screenshots/m6-05-journal.png)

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
  api/         FastAPI routes (auth, system, market, candles, analysis, intel, news, alerts, layouts, paper, risk, journal, WebSocket)
  worker/      heartbeat, commands, live quotes + alerts, paper order watcher, snapshot scanner, news poller
  execution/   paper fill rules (pure) + paper broker; asserts paper mode; reachable only via risk/
  risk/        risk rules, sizing, sessions, valuation (pure) + RiskEngine, the only order gate
  journal/     trade statistics (pure: expectancy, profit factor, R, drawdown)
frontend/src/  React + TypeScript (Vite); charts/ uses Lightweight Charts 5.4 (Apache-2.0, attribution shown);
               heatmap/ screener/ tug/ hold the pure logic behind those views;
               paper/ holds the ticket, positions, equity curve and risk panels
```
