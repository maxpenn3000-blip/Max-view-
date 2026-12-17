# TraderView: status

## Milestone 3: Market data & charting. Status: complete (pending your review)

Verified 2026-12-17 on the full Docker Compose stack through nginx (25/25 browser checks)
and with 107 backend tests + 27 frontend tests. Prices in the screenshots are real
Coinbase data at the time of the run.

### Works (tested against real data)

| Area | What works | Evidence |
|---|---|---|
| Crypto data (no key) | Coinbase candles, ticker and WebSocket stream; Kraken as automatic fallback (REST + WS v2) | Parsers tested on **recorded real responses**; opt-in live tests pass (`TV_LIVE_TESTS=1`) |
| Candle service | `GET /api/candles?symbol&tf&limit`: source chosen per instrument; closed bars cached in Postgres/TimescaleDB with a fetch log, so only the forming tail is re-fetched; never mixes vendors within a series | Integration tests (cache hit → 1 tail request) |
| All 8 timeframes | 1m 5m 15m 1h 1D are native at Coinbase; **30m, 4h and 1W are built from the same vendor's smaller real bars** (UTC buckets, weeks start Monday) and the chart says so | Aggregation unit tests; e2e checks 15m/30m/4h/1W live |
| Honesty about gaps | Missing bars are reported as gaps, never filled; Kraken's 720-bar history limit is disclosed; failover to Kraken is disclosed on the chart; if every source fails the API returns 502 and the chart draws nothing | Integration + component tests |
| No source = says so | Instruments without a ready source (forex/stocks/ETFs until keys are added, futures/spot metals until a paid feed is approved) show the reason and clickable proxies, e.g. NG1! → UNG | e2e + screenshot `m3-07` |
| Live quotes | Worker streams only what is on screen (Redis interest set with expiry) plus symbols with active alerts; reconnect with jittered back-off; source marked down after 3 failures and quotes move to the next source; quotes reach the browser over the existing WebSocket | Integration tests (stub stream + failover), live end-to-end test |
| Price alerts | Create/cancel/list; evaluated **on the server** (keep working with the browser closed); "crosses above/below" between two consecutive real quotes from the same source; never fires on simulated/historical data, on the first observation, or across a source switch; atomic trigger + audit log entry + browser toast | Unit + property tests, integration test, e2e alert fired by a real Coinbase quote (`m3-04`) |
| Charts UI | Lightweight Charts 5.4: candles + volume, zoom/pan, crosshair, 8 timeframe buttons, feed-class badge, source, live quote line, alert lines | e2e + screenshots |
| Layouts | 1, 2 (side/stacked), 3 (side/stacked) and 4-pane grids; any symbol per pane; crosshair sync; optional timeframe sync; save / save-as / open; default layout restored on load | e2e: saved 4-pane layout restored after reload |
| Replay | Click a bar to start; play/pause/step/speed; banner **REPLAY** and badge **HISTORICAL**; live price line, alerts and refetching are off while replaying | Component test + e2e (`m3-05`) |
| Licences | Lightweight Charts attribution logo on every chart + notice in Settings | e2e |

### Built but not verified against the live service

These adapters are written to the providers' documentation, with parsing tests on
documentation-shaped payloads. They activate when you add the free keys to `.env` on your
machine. Until then the app shows those instruments as "no connected source".

- **OANDA** (forex: candles, bid/ask pricing; needs `TV_OANDA_API_TOKEN` + `TV_OANDA_ACCOUNT_ID`)
- **Alpaca** (US stocks/ETFs, IEX feed; needs `TV_ALPACA_KEY_ID` + `TV_ALPACA_SECRET_KEY`)
- **FRED** (VIX, 10Y/2Y yields, broad dollar index as daily **line** series labelled
  HISTORICAL; needs `TV_FRED_API_KEY`)

### Not built yet / limitations

- Drawing tools and indicators (RSI, MACD, ATR, moving averages) → Milestone 4. The layout
  format already stores them per pane.
- Futures and spot metals still have no free legitimate source for US users (paid Databento,
  disabled until you approve it).
- OANDA/Alpaca quotes are polled (2 s / 5 s) rather than streamed; streaming comes after the
  keys are verified live.
- The forming candle refreshes every 15 s (intraday) / 60 s from the vendor rather than being
  built from ticks; sampled ticks could misstate a bar's high/low.
- Chart times are shown in UTC.

### Bugs found and fixed during this milestone

1. **Leaving the Charts page blanked the whole app**: on unmount the chart was destroyed
   before its series were removed, and the resulting error unmounted the app. Fixed, with a
   regression test verified to fail on the old code. A page-level error boundary now keeps
   the shell alive if any page crashes.
2. **New alerts could miss the first crossing**: the worker picked up new alerts on its next
   cycle (up to 2 s), during which a fast market could pass the level. Alerts now go live as
   soon as they are created.
3. OANDA needs an account id for pricing; the registry now requires both settings before it
   reports OANDA as ready.

---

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
| ~~3: Market data & charting~~ | Done (see above). Open: live verification of OANDA, Alpaca and FRED once keys are in `.env` |
| **4: TA & drawing tools** | Indicators (MA, RSI, MACD, ATR, volume) and detectors (FVG, order blocks, BOS, CHoCH, liquidity sweeps, equal highs/lows, S/R, Fibonacci, opening-range breakouts), each with symbol, timeframe, detection time, levels, direction, confirmation status and invalidation, never presented as a signal; drawing tools persisted per layout |
| 5: Heatmaps, screener, intelligence | Heatmap, screener, cross-market confirmation engine (independent of the primary signal), EIA/NOAA/COT adapters, news and calendar |
| 6: Paper trading, risk, journal | Paper broker, server-side risk engine with lockout, journal |
| 7: Hardening | Security review, load tests, backups, deployment guide |

**Still needed from you (all free, optional):** OANDA practice token + account id, Alpaca
Basic keys, FRED key, in `.env` on your machine only, never in chat or git. Crypto charts
work without any key.
