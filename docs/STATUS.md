# TraderView: status

## Deferred features, part 1: trailing stops. Status: complete (pending your review)

### Works (verified live on real BTC/USD quotes)

- **Trailing stop-loss** set on the ticket (Stop-loss → *Trailing*, a price distance or a %) or
  on an open position (Edit).
  - A long's stop follows the **highest bid** and a short's the **lowest ask** at that
    distance. It **only ever tightens**, then fills like any stop.
  - It moves only on quotes that could fill an order (real-time, fresh). Delayed, simulated
    or stale quotes never move it.
- **Risk checks, enforced by the backend.**
  - At entry, the stop is checked like a fixed stop at the trail distance from the expected
    fill (slippage included), and sizing uses the same starting stop.
  - After the fill it starts from the actual fill price; R is measured from that start.
  - On an open position, a new trail starts from the current bid/ask and is checked like any
    new stop (a wider risk is refused).
  - Re-sending the same trail, e.g. when only the target is edited, keeps the stop where it
    is, so it can't be loosened by accident.
- **Audit.**
  - The order row always holds the current stop and the best price.
  - Stop moves go to the risk log at most once a minute per order, with from → to, the
    number of moves and the quote.
  - The fill records the trail, the best price and the quote it filled on.
- **The worker runs it with no browser open.** A new best price is applied at once, and the
  worker's in-memory copy is refreshed, so a later cross of the raised stop is never missed.
- **Live run** (0.03% trail, deliberately tight): entry 48,676.22. The stop rose from 48,661.62
  to 48,694.19 (0.03% under a best bid of 48,708.80) and filled 41 s later at 48,684.16 on a real
  Coinbase quote: a small profit locked in.
- **UI:** "trails 1%" tags on the position and its working stop-loss; "Trail SL" line on the
  chart; the ticket explains where the stop starts.

![Trailing stop on the ticket, position and working orders](screenshots/f1-01-trailing-stop.png)

![Trailing stop on the chart](screenshots/f1-02-trailing-stop-chart.png)

### Tests

- Backend: 249 passed, 2 skipped. New:
  - unit and hypothesis properties: the stop never loosens and never crosses the price that
    moved it;
  - 7 integration tests: follow-then-fill, no move on delayed/simulated/stale quotes, entry
    risk checks, sizing, converting an open position and back, live quote required, worker
    sync.
- I removed the worker's trail pre-check and the keep-the-trail rule one at a time: each
  removal is caught by a test.
- Frontend: 82 passed. Browser e2e: 61/61 (5 new trailing checks).
- One existing test pinned the migration version by name; it now reads the head from Alembic.
- Migration `0006_trailing_stops` adds three nullable columns with database constraints.

### Doesn't work / not done

- Trailing works for protective stop-losses only, not for trailing *entry* orders.
- No activation price: the trail starts moving at once.
- Forex/stock trailing stops use the same tested code but weren't run live (they need your keys).

### Remaining deferred features

Time-in-force (GTC/day), dragging bracket lines on the chart, journal CSV export, EIA/NOAA/COT
adapters, economic calendar, order-flow view, detection alerts.

---

## Milestone 7: Hardening (security, performance, backups, deployment). Status: complete (pending your review)

Details: [SECURITY.md](SECURITY.md) · [PERFORMANCE.md](PERFORMANCE.md) · [DEPLOYMENT.md](DEPLOYMENT.md).

### Works (verified on the running stack)

- **Security review**: 10 findings, each reproduced first and then fixed (table in SECURITY.md):
  - provider key leaking into logs;
  - cross-origin writes from other local ports;
  - logout not ending the session;
  - one global login limit anyone could exhaust;
  - nginx silently dropping security headers on scripts;
  - a broad CSP;
  - the 1 MB upload limit;
  - over-privileged containers;
  - unpinned dependencies;
  - the journal failing on a fresh install.
- **Sessions**: sign-out revokes the token on the server. **Sign out everywhere** (Settings)
  ends every session. Revocation checks fail closed if Redis is down.
- **Containers**: unprivileged nginx, read-only filesystems, all capabilities dropped, log
  rotation. Only loopback ports are published.
- **Dependencies**: pinned (`backend/constraints.txt`); pip-audit and npm audit find
  nothing and now run in CI.
- **Backups**: `scripts/backup.sh` (verified dumps, checksums, retention, optional
  `--skip-candles`) and `scripts/restore.sh` (`--verify` into a scratch database with row-count
  comparison; `--yes` swaps databases and keeps the previous one). A full round trip restored
  exactly the backed-up journal, paper account, append-only risk-audit trigger and candle
  hypertable.
- **Load test** (`backend/scripts/loadtest.py`, real quotes only):
  - WebSocket: 16 sockets, 0 lost events, fan-out spread p95 2.7 ms, quote freshness p95
    164 ms, 17th socket refused;
  - HTTP: interactive p95 162 ms; stress 44.8 req/s with 0 errors.
- **Deployment guide**: local; private server over Tailscale (recommended); public HTTPS via
  Caddy (`deploy/compose.vps.yml`). The HTTPS mode was run here with Caddy's internal
  certificate: redirect, HSTS, Secure cookie, API and live WebSocket quotes over HTTPS,
  cross-origin writes refused, spoofed client-address headers ignored.
- `scripts/set-password.sh` changes the owner password (tested on a copy of `.env`).

### Performance fixes from the load test

1. **Candle requests were slow even when cached** (p50 ~0.9 s). Each one re-fetched the forming
   bar from the provider and queued behind its rate limit. Now: one fetch per series per 5 s,
   shared by concurrent requests.
2. **Every analysis call rewrote all detections** to the audit table (~80 ms for 233 rows).
   Unchanged rows are now skipped, and their `last_seen_at` is refreshed at most once a minute.
   New and changed detections are still written immediately.

Combined: stress throughput rose from 24.5 to 44.8 req/s; p95 fell from 1,078 to 348 ms.

### Budget change (stated plainly)

My first budget was HTTP p95 ≤ 300 ms at 8 concurrent requests. After the fixes it measured
~350 ms: one API process tops out near 45 req/s. That is about 15× what the UI actually sends,
so the budget is now split:
- interactive latency: 2 concurrent requests, ≤ 300 ms (passes at 162 ms);
- stress capacity: ≥ 30 req/s, p95 ≤ 1 s (passes).

### Tests

- Backend: 239 passed, 2 skipped (unit + integration against PostgreSQL/TimescaleDB and
  Redis). New: log redaction, origin rule, revocation, sign-out-everywhere, cross-origin
  HTTP/WebSocket refusal, per-client login limit, tail cache/single-flight, detection write
  memo, journal on a fresh install.
- Frontend: 79 passed, typecheck clean.
- Browser e2e: 56/56. New: CSP and headers, cross-origin write refused, copied cookie refused
  after sign-out, no CSP console errors.
- Lint: ruff clean, 6/6 import contracts kept; bundle secret scan clean.

![Settings: session controls](screenshots/m7-01-settings-session.png)

### Doesn't work / not done

- No two-factor login. For a server, use the private-network option.
- Backups are not encrypted by the script (the guide shows how).
- Not verified here: a real domain with a public certificate (only Caddy's internal CA on
  localhost); Tailscale itself; a Windows Task Scheduler backup. All are documented, not run.
- Browser rendering performance and multi-day uptime were not measured.
- Nothing in M7 is mocked.

### Remaining work

All seven planned milestones are done. Open items, none started without your go-ahead:
- Your free keys (OANDA, Alpaca, FRED) for live verification of forex, stocks and indices.
- Deferred features (trailing stops now done): time-in-force, chart-drag bracket edits, journal CSV
  export, EIA/NOAA/COT adapters, economic calendar, order-flow view, detection alerts.
- REA on your computer (optional; needs your approval).
- **Live trading is not built and stays off.** It needs your explicit approval as a separate
  integration with its own independent risk controls.

---

## Milestone 6: Paper trading, risk engine, trade journal. Status: complete (pending your review)

Verified 2026-12-22 on the full Docker Compose stack through nginx (**52/52 browser checks**,
9 new for M6), with **227 backend tests** (2 skipped live tests) and **79 frontend tests**.
All six import-linter contracts hold. Every order in the screenshots was filled from a real
Coinbase BTC/USD quote at that moment.

**Paper only.** No broker connection exists. `execution/` asserts paper mode at import, and
a test fails the build if an order route appears anywhere but `/api/paper/*` or `/api/risk/*`,
or if `execution/` or `risk/` gains a network client.

### Works (tested)

| Area | What works | Evidence |
|---|---|---|
| Fill rules (`execution/fills.py`, pure) | Market orders fill at ask/bid plus adverse slippage. Limit orders fill at the touch once reachable, **never worse than the limit**. Stop orders fill at the touch plus slippage, so a gap fills at the gapped price. Stop-limit orders arm on the stop, then act as a limit. With no bid/ask, a modelled spread around the last price is used and **every such fill is labelled "modelled"**. No order book: an order fills in full or not at all | Unit tests + hypothesis properties (limit never worse than limit; market fill = expected entry) |
| Paper broker (`execution/broker.py`) | Positions, fills, and SL/TP child orders. OCO: when the stop or target fills, the other is cancelled. Partial closes resize the child orders. Realized P&L, fees and cash. Each fill stores the quote it used (bid/ask/last, source, feed class, timestamp) | Integration tests: bracket, SL with OCO, partial close then TP, limit, stop-limit |
| **Risk engine (`risk/engine.py`)**, the only gate | Every order runs **all** checks with no early exit, so the audit is complete: lockout, tradable, live quote (realtime, or delayed only if allowed; ≤30 s old), quantity step, FX conversion to USD, positive equity, stop-loss side, take-profit side, **risk per trade** (stop distance + exit slippage + round-trip fees; no stop means the whole value counts as risk), **exposure per asset class**, **daily loss**, max open positions. Each mutation locks the account row (`SELECT … FOR UPDATE`), so concurrent orders can't both pass | 17 integration tests incl. concurrency (5 parallel orders, max 1 position → exactly 1 accepted) |
| Live-quote rule | A DB check constraint makes a fill on a simulated or historical quote impossible even if code is wrong | Integration test |
| Daily-loss lockout | When session loss reaches the limit (default 3% of session-start equity): lockout until the session reset (17:00 America/New_York by default), working entry orders cancelled, banner shown. **No unlock route.** Exits (close, SL/TP) are never blocked. Self-lockout button for a cooling-off period | Integration test |
| Settings | Stricter changes apply immediately. Looser changes (and session-time changes) wait for the next session reset and are shown as pending. A never-traded account applies everything at once | Integration test + UI (`m6-04`) |
| Audit | Every decision goes to `risk_events`, which is **append-only** (a DB trigger rejects UPDATE/DELETE) | Integration test; risk log tab (`m6-03`) |
| Sizing | "Size from stop-loss": quantity = risk budget ÷ per-unit risk, rounded *down* to the instrument step. It uses the same expected fill price and formula as the risk check, so a suggestion passes on the same quote | Hypothesis property + integration test |
| Worker | Watches paper symbols even with no browser open. Exits are processed before entries. Marks refresh every 5 s; the engine check (pending settings, session baseline, daily loss, equity snapshots) runs every 5 s | Integration test; **live**: the worker filled a BTC take-profit at 17:38:40 UTC on a real quote |
| Paper Trading page | Tiles (equity, cash, unrealized, session realized, daily-loss meter, open/limit, closed trades), ticket with live quote and feed badge, the server's decision listing every check with value and limit, positions (edit SL/TP, close all or part), working orders (cancel), equity curve, fills, risk log, risk rules, reset (only when flat) | Component tests + e2e (`m6-01` … `m6-04`) |
| Chart integration | An open position draws entry/SL/TP lines on its chart and supplies the Tug-of-War levels (read-only, tagged "paper long/short"). "Plan a paper trade from this detection" pre-fills the ticket with the detection's levels and links the detection id to the trade | e2e (`m6-06`, `m6-07`) + component test |
| Trade journal | Every paper trade is listed automatically. Per trade: title, setup, tags, 1–5 execution rating, notes, screenshots (file or paste; PNG/JPEG/WebP checked by magic bytes, 5 MB each, 12 per entry). Free-standing notes. Stats: win rate, net P&L, expectancy, profit factor, average R, max drawdown, longest losing streak, grouped by tag/setup/symbol/side, with a small-sample warning | Integration + component tests + e2e (`m6-05`) |

### Not verified / limitations

- **Live paper trading works only for crypto in this environment.** Forex, stocks and ETFs
  need your free keys for live quotes; until then their orders are rejected by the live-quote
  check. **Futures have no feed**, so futures orders are always rejected (multipliers are in
  place: ES 50, NQ 20, CL 1000, GC 100, …).
- Stock orders outside market hours are rejected as stale (no live quote), by design.
- No order book or liquidity model: fills are all-or-nothing at the touch. No margin model:
  per-asset-class exposure caps stand in for leverage limits (forex 500%, futures 300%,
  others 100% of equity).
- **If the worker is down, stops are not watched.** They fill on the next quote after it
  restarts, at that (possibly gapped) price. Same as a real gap.
- Whole-share quantities for stocks/ETFs; crypto to 1e-8.
- Instruments priced in another currency need a live conversion quote (e.g. EUR/USD);
  without one the order is rejected. Open positions fall back to the entry FX rate, labelled.
- A market order sized off a very tight stop is sensitive to price movement between sizing
  and submitting; if the price moves, the risk check can reject it. That is the safe
  direction, but resize before resubmitting.
- The session's starting equity is recorded on the first check of each session.

### Bugs found and fixed during this milestone

1. **Take-profit inside the entry fill (found live on BTC).** Stop-loss/take-profit placement
   and trade risk were measured from the raw ask, but market fills add slippage. A buy with
   its target between the ask and the slipped fill passed the checks, filled above its own
   target, and the worker closed it at once. Risk was also understated by the entry
   slippage. Now one pure function, `expected_entry`, gives the expected fill (market:
   touch + slippage; stop: stop or touch + slippage; limit/stop-limit: the limit) for both
   the checks and sizing. The size endpoint takes the order type, so the ticket no longer
   guesses. A regression test reproduces the live case; a property test pins market fills to
   the expected entry.
2. Returned ORM objects were expired by an explicit rollback, and new orders lacked their
   instrument (DetachedInstanceError). Fixed: no explicit rollback; instrument attached.
3. `updated_at` with SQL `onupdate` expired rows after commit. Now set in Python.
4. Import cycle (broker → risk). Broker made self-contained; a new contract forbids
   `execution` from importing upward.
5. The journal imported `app.execution` (a contract violation). It has its own rounding helper now.
6. The decision panel's value/limit column overflowed the ticket and printed prices with ten
   decimals. Values now wrap under the message, and trailing zeros are trimmed.
7. Several test expectations of my own were wrong (e.g. a no-stop order correctly fails both
   stop-loss and risk-per-trade; a stop-limit second fill was correct). Each was checked
   against the rule before changing the test.

### Remaining work

- **M7:** hardening, backups, performance, and a security review.
- Carried into later work:
  - Trailing stops, time-in-force (GTC/day), and bracket edits from the chart by dragging lines.
  - A liquidity/partial-fill model and a margin model, if you want more realism.
  - Paper fills for forex/stocks once your OANDA/Alpaca keys are in `.env` (code paths are tested; live not verified here).
  - Journal export (CSV) and equity-curve benchmarks.
  - Items carried over from M5 (Order Flow, EIA/NOAA/COT, economic calendar, detection alerts).
- **Live trading is not built and stays off.** It needs your explicit approval as a separate
  integration with its own independent risk controls.

---

## Milestone 5: Heatmaps, screener, news, cross-market confirmation (+ Tug-of-War view). Status: complete (pending your review)

Verified 2026-12-19 on the full Docker Compose stack through nginx (**43/43 browser checks**,
7 of them new for M5), with **172 backend tests** and **73 frontend tests**. Heatmap,
screener, confirmation and Tug-of-War screenshots use real Coinbase data at the time of the
run. News headlines are real Federal Reserve and EIA releases.

Confirmation states and detections are **evidence, not trading signals**. Every response and
panel says so.

### Works (tested)

| Area | What works | Evidence |
|---|---|---|
| Market snapshots (worker) | Every 5 min (or on "Rescan now") the worker computes daily metrics for each instrument with a ready source: 1D/1W/1M change, RSI 14, distance from the 50/200-day averages, ATR %, 20-day high/low flags, relative volume, 20-day $ volume. It also scans 15m, 30m and 4h for recent detections (last 3 closed bars), which are written to the audit trail | Unit + integration tests; live scan on Docker 5/5 ok |
| Heatmap | Squarified treemap of **all 66 instruments**. Group by asset class or sector. Size equal, or by 20-day $ volume (√-scaled; instruments without volume are sized at the median and flagged). 7 colour metrics: 1D/1W/1M change, RSI, relative volume, vs 200D average, ATR %. Diverging blue↔grey↔red or single-hue scales, value printed on every tile. **No-data tiles say why.** Click opens the chart | Unit tests (layout areas, no overlap, colours) + component tests + e2e (`m5-01`) |
| Screener | Every instrument, sortable (missing values always last), filters: text, asset class, numeric ranges (a missing value never passes a range), 20D high/low, recent detection by kind, direction and timeframe (15m/30m/4h). 9 presets (bullish/bearish BOS/CHoCH, fresh FVG, sweep, new 20D high/low, RSI ≥70/≤30, RVOL ≥2) | Unit + component tests + e2e (`m5-02`) |
| Relationship graph (`app/intel`, pure) | ~55 documented relationships (sign + mechanism) between markets, plus **independence groups**: SPX/SPY/ES1! etc. count as one exposure, so the same market is never counted twice as evidence | Unit tests on graph integrity |
| Relationship statistics | Log-return correlation, beta, lead/lag (±3 bars), each reported **with its n and window**, plus stability across 3 sub-windows | Unit tests |
| Cross-market confirmation | `GET /api/confirmation`. **Imports nothing from the TA engine** (a new import-linter contract enforces it). Uses only bars closed by the detection time (no look-ahead); stale series count as missing data. A relationship must currently hold (sign and minimum correlation) to vote, and a move must be meaningful (z ≥ 0.5). One vote per independence group. States: agree / disagree / mixed / missing_data / insufficient_evidence, with a summary, per-market evidence and limitations (overlap, delayed data, unstable correlation, missing markets). One disagreeing market alone gives *insufficient evidence*, not *disagree*. Every run is stored in `confirmation_runs` with engine and graph versions | 14 unit tests + 5 integration tests + e2e (`m5-05`: a real BTC FVG returned *insufficient evidence*, with ETH n=119, r=0.87) |
| Confirmation in the UI | "Check related markets" on each detection (on demand, because it loads several series and writes an audit row); "Related markets" in the analysis panel shows each relationship's live statistics | Component tests + e2e |
| News | `NewsProvider` contract; **official RSS adapter** (Fed press releases, EIA Today in Energy: free, no key, parsed with defusedxml); **Alpaca News** adapter (Benzinga headlines, uses your Alpaca keys). Stored deduplicated in `news_items`, tickers mapped to TraderView symbols (BTCUSD → BTC/USD). The worker polls every 5 min, and each source's health is shown. `GET /api/news` (symbol, source, category, text, paging), `/api/news/sources`. News page: headline + summary + link to the publisher, symbol chips, filters. Nothing is summarised, scored or rewritten | 9 unit + 1 integration + 2 component tests + e2e (`m5-03`: 39 real items live) |
| **Tug-of-War view** (your request) | A per-pane toggle next to Candles, using the **same candles query and live quote stream**. Price ruler with the forming candle (body open→live price, wicks to high/low), Open anchor, High/Low ghost markers noting when in the round they were set, live-price callout with change since open. Spring-animated knot and rope (`requestAnimationFrame`, no per-frame React renders, respects reduced-motion). Rope tightens and glows with volume vs its 20-bar average. Fading trail of the round's path. Pressure meter. MM:SS (H:MM:SS for 4h/1D) countdown to bar close, which stamps a summary card into Recent Rounds at 00:00. Entry / Stop-loss / Take-profit pins (off-scale pins are clamped with an arrow, and a wrong-side stop gets a warning). View and levels are saved with the layout | 13 model tests + 4 component tests + toggle test + layout test + e2e (`m5-04`, `m5-06`) |

### Tug-of-War: what the pressure meter really is

- **Order Flow** is used only when every tick carries the aggressor side and size. None of the
  current free feeds forward that: the Coinbase and Kraken *ticker* channels give bid/ask/last
  only. So today the meter always reads **"Price Pressure Proxy"** and says which method it
  is using:
  1. **tick direction**: up-moves vs down-moves weighted by size, from at least 5 price changes;
  2. **bar geometry**: where the price sits in the bar's range, used until enough ticks arrive;
  3. **"insufficient data"**: with no movement at all, no value is shown.
- A bar the candles API hasn't returned yet is opened from the **first observed tick** and
  labelled so. If no bar is in progress (market closed), the view says so and shows nothing.
- The volume ratio uses bar volume from the candles API, so it updates on the chart's refresh
  cycle (15 s intraday), not tick by tick.
- Round cards record the values **as observed live at 00:00**; the provider's final bar can
  differ slightly, and the card says so on hover.
- Levels are manual for now; paper-trade positions will feed them in M6.

### Not verified / limitations

- **Live data is crypto-only in this environment.** Forex, stocks, ETFs and FRED need your
  free keys, so 61 of 66 heatmap tiles show "no source". Confirmation for equities and FX
  therefore returns *missing data* until keys are added.
- **Alpaca News is not verified live** (no keys here): it is built to the published API and
  covered by recorded-shape tests.
- Relationship signs come from documented economic mechanisms. Whether each one *currently
  holds* is measured on every run; a relationship that doesn't hold doesn't vote.
- The snapshot RSI/ATR use daily bars; the screener's detection columns use 15m/30m/4h.
- **Deferred, not built:** EIA data series (needs an EIA key), NOAA weather, CFTC COT
  positioning, and the economic calendar. There is no free official calendar API reachable
  from here. Placeholder or scraped data would break the no-fabrication rule.
- Session-only workaround for this sandbox: hosts allowed mid-session (Fed, EIA) don't
  resolve inside containers, so the e2e run routed the worker through the sandbox proxy with a
  scratch override. On your machine no override is needed.

### Bugs found and fixed during this milestone

1. **Duplicate order blocks (pre-existing since M4).** Two consecutive structure breaks could
   select the same order-block candle, so it was reported twice. The duplicate made the audit
   upsert fail for SOL/USD on the first live scan. Fixed in the detector; also, the audit
   writer now skips and logs repeated IDs. A new hypothesis test over 60 random series fails
   on the old code.
2. **Coinbase HTTP 400 on the live tail (pre-existing since M3).** When a 300-bar chunk
   boundary fell after "now", the adapter requested a chunk starting in the future; the
   candle service then failed over to Kraken. Chunks now stop at the current time.
   Regression test added.
3. **Tug-of-War round cards lost their volume and pressure.** At 00:00 they were read from
   the render after the round had ended. Now stamped from a snapshot of the round's last live
   render. Caught by the component test.
4. EIA's feed rejected the narrow `Accept` header (HTTP 406). It is broader now; verified live.
5. Four of my own test expectations were wrong (ruler tick counts, the number of price
   changes, price formatting). I checked each against the code's definition before changing
   the test.

### Remaining work

- **M6:** paper trading with backend-enforced risk limits, and the journal. Open positions
  will feed the Tug-of-War Entry/SL/TP pins.
- **M7:** hardening, backups, performance, and a security review.
- Carried over:
  - Real **Order Flow** for the pressure meter: subscribe to Coinbase `matches` / Kraken
    `trade` (every trade with aggressor side), aggregate per bar in the worker, and add the
    fields to quote events. The client already switches automatically.
  - EIA series, NOAA, COT and the economic calendar (each needs a key or an approved source).
  - Alerts on detections and on confirmation state changes.
  - Editable detector and confirmation parameters in the UI; dragging drawing anchors.
  - Live verification of OANDA, Alpaca (market data and news) and FRED once you add keys.
  - Futures and metals data (needs approval of a paid feed).

---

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

- ~~M5~~ done (see above).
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
| ~~4: TA & drawing tools~~ | Indicators (MA, RSI, MACD, ATR, volume) and detectors (FVG, order blocks, BOS, CHoCH, liquidity sweeps, equal highs/lows, S/R, Fibonacci, opening-range breakouts), each with symbol, timeframe, detection time, levels, direction, confirmation status and invalidation, never presented as a signal; drawing tools persisted per layout |
| ~~5: Heatmaps, screener, intelligence~~ | Done (see above), plus the Tug-of-War view. Deferred: EIA/NOAA/COT adapters and the economic calendar |
| ~~6: Paper trading, risk, journal~~ | Done (see above): paper broker, backend risk engine with lockout and append-only audit, journal |
| ~~7: Hardening~~ | Done (see above): security review and fixes, load test and budgets, backups/restore, deployment guide |

**Still needed from you (all free, optional):** OANDA practice token + account id, Alpaca
Basic keys, FRED key, in `.env` on your machine only, never in chat or git. Crypto charts
work without any key.
