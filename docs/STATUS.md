# TraderView: status

## Milestone 2: Foundation. Status: complete (pending your review)

Verified 2026-12-12 on the full Docker Compose stack (TimescaleDB 2.24 / PG16, Redis 7,
API, worker, nginx + SPA) and on plain PostgreSQL 16.

### Works (tested)

| Area | What works | Evidence |
|---|---|---|
| Docker | `docker compose up --build` starts db, redis, api, worker and web; health checks gate start-up order; all ports bound to 127.0.0.1 | Stack started healthy; e2e run against it |
| Database | Alembic migration `0001_foundation`: instruments, provider symbols, candles (**TimescaleDB hypertable** when available), chart layouts, audit log | Upgrade → downgrade → upgrade tested on TimescaleDB *and* plain Postgres |
| Data integrity | DB rejects candles with unknown feed class or impossible OHLC; audit log is append-only (DB trigger) | Integration tests |
| Provenance model | Every candle/quote must carry `source`, `feed_class` (realtime / delayed / historical / simulated), `delay_seconds`, `as_of`; delayed data must state its delay | Unit + property tests |
| Market-data architecture | Provider contract, adapter registry with status (ready / needs key / scheduled / paid-disabled), token-bucket rate limiter, jittered reconnect back-off | Unit tests |
| Provider declarations | 9 adapters declared: OANDA, Alpaca, Coinbase, Kraken, FRED, EIA, Finnhub (free) and Massive, Databento (paid, **disabled**: they stay off even if a key is present) | Unit + API tests |
| Instrument catalog | 66 instruments, every asset class first-class (forex 8, stocks 11, ETFs 17, futures 11, commodities 6, indices 8, crypto 5); per-instrument coverage report; proxies labelled | Unit + API + e2e tests |
| Auth | Single-user password (scrypt), HMAC-signed HttpOnly SameSite=Strict cookie, login rate limit, failed logins audited | Integration tests |
| API | Health/readiness, system status, worker round trip, meta, providers (never returns key values), instruments + search, saved chart layouts (CRUD with validation) | 61 backend tests |
| Real-time | Worker → Redis pub/sub → API WebSocket → browser; reconnect with back-off; client cap; subscriptions released on disconnect | Integration + e2e tests |
| Paper-only | `EXECUTION_MODE` is a constant, not a setting; no live-broker code exists; only `app.risk` may import `app.execution` | Unit tests + import-linter |
| Architecture boundaries | 4 import-linter contracts (pure analysis modules; domain independence; market data cannot touch execution; execution only via risk) | `lint-imports` in CI |
| Frontend | Dark app shell, all 9 sections, live system dashboard, asset-class coverage, Markets browser for all 7 classes, global symbol search, Settings (credential presence only), login/logout, mobile layout | 14 component tests, 16 browser checks |
| Secret hygiene | Bundle scan for credentials/connection strings/source maps (verified to catch a planted leak) | `scripts/check-bundle-secrets.sh` |

### Not built yet (by design, later milestones)

- **No market data is fetched.** All adapters are declarations; prices, candles and charts
  arrive in Milestone 3. The UI says so wherever prices would appear. Nothing is mocked.
- Charts, Heatmaps, Screener, News, Paper Trading and Journal pages are labelled placeholders.
- Risk engine and paper broker (Milestone 6). Only the paper-only guard exists.

### Known limitations

- **Futures and spot metals have no free legitimate source for US users.** They show the
  paid source (disabled) and labelled ETF/futures proxies until you approve Databento.
- FRED index series are daily and lag; they will be labelled HISTORICAL, not live.
- The CI workflow is written, but I could not run GitHub Actions from this session.

### Bugs found and fixed during this milestone

1. **WebSocket reconnect storm** (frontend): an unstable effect dependency reopened the socket
   on every render. Fixed; there is now a regression test (verified to fail on the old code) and
   an e2e check that exactly one socket is opened.
2. **Redis subscription leak** (backend): clients that dropped during WebSocket setup never
   released their subscription; the storm above exhausted the pool (101 leaked connections).
   Fixed with full try/finally cleanup and a 16-client cap; there is now a churn test
   (60 abrupt disconnects → 0 subscriptions left).
3. **Catalog modelling error**: WTI spot and the CL future pointed at the same feed. The DB
   uniqueness constraint caught it; spot commodities now reference futures/ETFs as proxies.

## Remaining work

| Milestone | Scope |
|---|---|
| **3: Market data & charting** | Implement OANDA, Alpaca, Coinbase/Kraken and FRED adapters against the real APIs (needs your free keys); candle ingestion and caching; Lightweight Charts 5.4 with all 8 timeframes, zoom/pan, crosshair, volume; 1–4 pane layouts using the saved-layout API; price alerts; historical bar-by-bar playback (labelled REPLAY) |
| 4: TA & drawing tools | Indicators and SMC detectors (FVG, order blocks, BOS, CHoCH, sweeps, equal highs/lows, S/R, Fibonacci, ORB, volume); drawing tools persisted per layout |
| 5: Heatmaps, screener, intelligence | Heatmap, screener, cross-market confirmation engine (independent of the primary signal), EIA/NOAA/COT adapters, news and calendar |
| 6: Paper trading, risk, journal | Paper broker, server-side risk engine with lockout, journal |
| 7: Hardening | Security review, load tests, backups, deployment guide |

**What I need from you for Milestone 3 (all free):** an OANDA practice-account API token,
Alpaca Basic API keys, and a FRED API key. You put them in `.env` on your machine; they are
never pasted into chat or committed.
