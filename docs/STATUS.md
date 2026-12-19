# TraderView: status

## Milestone 4: Technical analysis & drawing tools. Status: complete (pending your review)

Verified 2026-12-19 on the full Docker Compose stack through nginx (**36/36 browser checks**,
11 of them new for M4), with **141 backend tests** (+2 opt-in live tests, also passing) and
**43 frontend tests**. Detections in the screenshots were computed from real Coinbase
BTC/USD bars at the time of the run.

Every detection is **pattern detection, not a trading signal**. The API, the analysis panel and
every individual detection say so.

### Works (tested)

| Area | What works | Evidence |
|---|---|---|
| TA engine (`app/ta`, pure) | Deterministic, no I/O, no imports of execution/risk/persistence (enforced by import-linter). Runs only on **closed** bars; the forming bar is excluded and the response says so | 28 unit tests incl. a **hypothesis no-look-ahead test**: anything known at bar *k* is identical when more bars are added (only its status may change) |
| Indicators | SMA, EMA, RSI (Wilder), MACD 12/26/9, ATR (Wilder), relative volume | RSI checked against the published Wilder worked example; MACD/EMA checked against their definitions |
| Detectors | Swing highs/lows, BOS, CHoCH, order blocks, liquidity sweeps, fair value gaps, equal highs/lows, support/resistance zones, Fibonacci retracement of the latest leg, opening-range breakouts (NY 09:30 for US instruments, London 08:00 for FX, 00:00 UTC for crypto; DST-aware), volume spikes | One unit test per detector on hand-built bars; e2e on live data (11 kinds found on BTC/USD 15m) |
| Required fields | Every detection has symbol, timeframe, `formed_at`, `detected_at` (close of the completing bar), price levels, bullish/bearish/neutral, status (confirmed / mitigated / invalidated) with a timestamped history, the **invalidating condition** in words plus its level, a plain-language explanation and the parameters used | API integration test + e2e check on every live detection |
| Analysis API | `GET /api/analysis?symbol&tf&limit&modules&indicators` over the same cached candles as the chart; runs in a worker thread; unavailable instruments and line series (FRED) return "unavailable", never a guess | 5 integration tests |
| Audit trail | Migration `0003_detections`: each detection is upserted with `first_seen_at` (when the platform first reported it), `last_seen_at` and `status_changed_at`; only real (realtime/delayed/historical) data is recorded; `GET /api/detections` | Integration test (no duplicates on re-run, first sighting kept) + e2e |
| Chart overlays | Boxes for FVG/OB/S-R/opening range, lines for BOS/CHoCH/EQH/EQL/sweeps, Fibonacci ladders, markers for sweeps/volume spikes; mitigated = faded, invalidated = dashed and hidden unless asked; the latest *N* per kind on the chart (default 3), every detection in the panel | Unit tests on the geometry; screenshots `m4-01`, `m4-02` |
| Analysis panel | Module toggles, "show invalidated", detection list (newest first) with direction, status, time, levels, explanation, invalidation, status history and parameters; click to zoom the chart to it; click a shape on the chart to open it | Component tests + e2e |
| Indicators on charts | EMA/SMA on the price pane; RSI (30/70), MACD (line/signal/histogram), ATR and relative volume each in their own pane; values come from the server, not recomputed in the browser | Component tests + e2e (`m4-01`) |
| Drawing tools | Trend line, ray, horizontal line, rectangle, Fibonacci, measure (price change, %, bars, duration). Anchored to **bar time and price** (can extend past the last bar), so they survive zoom, reload and timeframe change. Select by click, Delete/Backspace or toolbar to remove, Esc to cancel | Component test + e2e (`m4-03`) |
| Saved layouts | Indicators, drawings and analysis settings are saved per pane with strict server-side validation (types, point counts, colours, module names); layouts saved before M4 still load | Integration test + e2e (saved, reloaded, restored) |
| Replay + analysis | During replay only detections **already known at the replayed bar** are shown, with the status they had then; indicators stop at that bar | Unit tests + e2e (`m4-04`: 43 known in replay vs 70 live) |
| Preferred timeframes | 15m, 30m and 4h are marked in every pane's timeframe bar | e2e analysis on 15m, 30m, 4h |

### Not verified / limitations

- **Forex, stocks and ETFs** have not been analysed live because their sources need your keys.
  The engine doesn't depend on the source, and their opening-range sessions are covered by
  unit tests only.
- **Support/resistance and Fibonacci depend on the window.** S/R clusters every swing in the
  analysed window and Fibonacci uses its latest leg, so both can change as new bars arrive.
  They are flagged `window_dependent`, excluded from the no-look-ahead guarantee and
  **hidden during replay**.
- Analysis covers the latest 500 bars. Structure, order blocks and BOS/CHoCH start after a
  50-bar warm-up so their labels can't change when the window moves.
- Detector parameters use documented defaults; they are returned with every detection but
  can't yet be changed in the UI.
- Drawings can be selected and deleted but not yet dragged to edit, and there's no UI yet for
  colour or text labels (the saved format supports both).
- Detections are computed when a chart asks for them (every 60 s while open). There are no
  background scans and no alerts on detections yet.
- Crypto volume is the source exchange's volume, not consolidated market volume.

### Bugs found and fixed during this milestone

1. **Two-click drawings never finished when placed quickly.** The chart library swallows a
   second click within 500 ms that is more than 5 px from the first: it fires neither a click
   nor a double-click. Drawing now uses native clicks on the chart element (a drag is still a
   pan). Found by the e2e run, which now covers it.
2. **Replay could show S/R and Fibonacci built partly from later bars** (look-ahead). Fixed
   by flagging window-dependent detections in the API and hiding them in replay; covered by a
   unit test and an e2e check.
3. Oscillator panes were squeezed when several were added at once; heights are now set after
   all panes exist.
4. Three expectations in my own first-draft TA tests were wrong (MACD signal start index, the
   order-block candle, and the RSI reference data, which I had entered with rounded prices).
   I checked each by hand against the definitions before correcting the test, not the code.

### Remaining work

- **M5:** heatmaps, screener, news, and the cross-market confirmation engine (independent of
  the primary detection).
- **M6:** paper trading with backend-enforced risk limits, and the trade journal.
- **M7:** hardening, backups, performance, and a security review.
- Carried over:
  - Editable detector parameters in the UI.
  - Dragging drawing anchors; drawing colour and text.
  - Alerts on detections.
  - Live verification of OANDA, Alpaca and FRED once you add keys.
  - Futures and metals data (needs approval of a paid feed).

---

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
