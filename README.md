# TraderView

Personal multi-market trading terminal: forex, stocks, ETFs, futures, commodities, indices
and crypto. Analysis and **paper trading only**: no live-broker code exists in this codebase.

**Status:** all seven milestones are complete; deferred features are under way, starting
with **trailing stop-losses** (by price or %, risk-checked, tighten-only, live quotes only).
Milestone 7 hardened the stack:
- **Security review** with 10 findings fixed: secrets redacted from logs, same-origin checks,
  server-side sign-out and "Sign out everywhere", a per-client login limit, a strict CSP, and
  unprivileged read-only containers.
- **Backups**: verified dumps, plus a restore that can be test-run first.
- **Load test** on real quotes, with performance budgets.
- **Deployment guide**: local, private server, or public HTTPS.

Milestone 6 added paper trading on live quotes (market/limit/stop/stop-limit with SL/TP),
the backend risk engine (the only path to the paper broker, with an append-only audit log
and a daily-loss lockout), and the trade journal.
Milestone 5 added heatmaps, the screener, news, the cross-market confirmation engine and the
Tug-of-War view. Earlier milestones provide charts, server-computed indicators and explained pattern detections.
None of it is a trading signal. Crypto works with no keys (Coinbase, Kraken fallback); forex,
US stocks/ETFs and FRED indices activate when you add free keys to `.env`.
See [docs/STATUS.md](docs/STATUS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) · [docs/SECURITY.md](docs/SECURITY.md) · [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

![Trailing stop on a paper position](docs/screenshots/f1-01-trailing-stop.png)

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

```bash
./scripts/backup.sh                         # verified database backup -> backups/
./scripts/restore.sh --verify backups/….dump   # test-restore; --yes to replace the live DB
./scripts/set-password.sh                   # change the owner password
```

For a server (private network or HTTPS) see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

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
TV_URL=http://127.0.0.1:8080 TV_PASSWORD=… .venv/bin/python scripts/loadtest.py   # budgets (backend/)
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
deploy/        Caddy HTTPS front + VPS compose override
scripts/       init-env, set-password, backup, restore, bundle secret scan
frontend/src/  React + TypeScript (Vite); charts/ uses Lightweight Charts 5.4 (Apache-2.0, attribution shown);
               heatmap/ screener/ tug/ hold the pure logic behind those views;
               paper/ holds the ticket, positions, equity curve and risk panels
```
