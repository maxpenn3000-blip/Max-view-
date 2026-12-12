# TraderView

Personal multi-market trading terminal: forex, stocks, ETFs, futures, commodities, indices
and crypto. Analysis and **paper trading only**: no live-broker code exists in this codebase.

**Status:** Milestone 2 (foundation) complete. No market data is fetched yet (Milestone 3).
See [docs/STATUS.md](docs/STATUS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Dashboard](docs/screenshots/m2-02-dashboard.png)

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
TV_URL=http://127.0.0.1:8080 TV_PASSWORD=… npm run e2e      # browser checks + screenshots
./scripts/check-bundle-secrets.sh                           # after npm run build
```

## Layout

```
backend/app/
  domain/      asset classes, timeframes, provenance-carrying Candle/Quote
  marketdata/  provider contract, adapter registry, rate limiting, reconnect
  catalog/     instruments for all 7 asset classes + coverage reporting
  persistence/ SQLAlchemy models; migrations/ holds Alembic
  api/         FastAPI routes (auth, system, market, layouts, WebSocket)
  worker/      background process (heartbeat now; ingestion later)
  execution/   paper-only constant; reachable only via risk/
  risk/ ta/ intel/ news/ journal/   later milestones (boundaries already enforced)
frontend/src/  React + TypeScript (Vite)
```
