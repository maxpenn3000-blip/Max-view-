# TraderView — Milestone 1: Research, Architecture & Technical Specification

Status: **Approved 2026-12-12** (US resident · Vite + React + TypeScript · Tier 0 free data ·
REA optional on the owner's computer). Milestone 2 implemented: see `docs/STATUS.md`.

Research date: 2026-12-12. Prices and terms marked *(unverified)* came from
third-party aggregators and must be confirmed on the vendor's own pricing page
before any money is spent.

---

## 1. REA Agents v7.0.0 — findings

**What it is.** REA ("Reverse Engineer Anything", MIT, `morluto/rea`) is a local
MCP server + CLI that lets an agent inspect native binaries, JavaScript/Electron
apps, .NET assemblies, Android APKs, firmware, HAR/network captures and websites,
and returns *evidence* (code locations, call paths) plus stated limitations.

**Verified facts (from the repo at tag `rea-agents-7.0.0` → commit `fc6867c`, and the npm registry):**

| Item | Value |
|---|---|
| npm package | `rea-agents@7.0.0` (latest is now `7.1.0`; we pin 7.0.0 as requested) |
| Integrity | `sha512-aIQx6EVG94lYF0B6CR9LZY0Su+rfhekljIgEdCrAvB/YwIeL9heJYgDDXvKn/2XIbuggNLAs512JmWmAodGMng==` |
| Node requirement | `^22.23.4 \|\| ^24.22.1 \|\| >=26.12.1` (this container has 22.23.5 ✅) |
| Install size | ~200 MB unpacked |
| MCP transport | stdio, command `rea-agents mcp` |
| Native decompilers | optional: Hopper, Ghidra, IDA, Kuna (none needed for our use) |

**Installed?** No. `claude mcp list` shows no `rea` server in this environment.

**Registration options for Claude Code** (from `docs/getting-started/installation.md`):

1. *Whole client (default):* `npx rea-agents@7.0.0 setup --client claude_code` — writes
   `mcpServers.rea` to `~/.claude.json` and a skill to `~/.claude/skills`. Every project sees REA.
2. *One project only (recommended):* install without setup, then from the project directory:
   `claude mcp add --scope local rea -- /abs/path/node /abs/path/rea/scripts/rea.mjs mcp`.
   Docs explicitly warn against `--scope project` (it writes `.mcp.json` into the repo).
3. *Separate profile:* `CLAUDE_CONFIG_DIR=~/.claude-rea npx rea-agents@7.0.0 setup --client claude_code`.

Verification: `npx rea-agents@7.0.0 doctor --client claude_code --json`, `claude mcp list`,
then restart the Claude session and list the `mcp__rea__*` tools.

**Important caveat for this session:** this is an ephemeral cloud container. An MCP
server registered mid-session only appears after the session restarts, and the container
is discarded afterwards. To make REA persistent here it should go into the cloud
environment's setup script (or be installed on your own computer).

**Where REA actually helps TraderView** (honest assessment — it is not a market-data or charting tool):

- `rea audit-release-exposure` on our production frontend bundle: proves no API keys,
  internal hostnames or source maps leak to the browser (directly serves rule "never expose API keys").
- Analysing HAR captures of *our own* app to verify that only our backend is called from the browser.
- Inspecting compiled npm dependencies we ship (e.g. checking what a minified charting
  plugin really does) when source is unavailable.
- **Not** used to reverse-engineer TradingView's proprietary web app: its Terms of Use
  prohibit that, and the user's rules require respecting third-party terms. Lightweight
  Charts is open source, so we read its source directly.

## 2. Charting library selection

| Option | License | Fit | Verdict |
|---|---|---|---|
| **TradingView Lightweight Charts 5.4.0** (Dec 2026) | Apache-2.0; must show TradingView attribution (built-in `attributionLogo` option satisfies it) | Canvas, very fast, candlesticks/volume/multi-pane, plugin API (series primitives) for custom overlays | **Recommended** |
| TradingView Advanced Charts | Free, but **only for companies with public websites; explicitly not for personal use** | Full drawing tools built in | **Not eligible** for a personal terminal |
| KLineChart 10.1 | Apache-2.0 | Built-in drawing tools and indicators; smaller ecosystem | Fallback if drawing tools prove too costly to build |
| ECharts / Highcharts Stock | Apache / commercial | Generic, less finance-native | Not recommended |

Consequence: drawing tools (trendline, horizontal ray, rectangle, Fibonacci, measure)
and pattern overlays (FVG boxes, order-block zones, BOS/CHoCH markers) are built by us as
Lightweight Charts *primitives*. That is real work and is scheduled in Milestone 4.

## 3. Market-data provider comparison

Every quote and candle in the system carries `source`, `feed_class`
(`realtime | delayed | historical | simulated`), `delay_seconds` and `as_of`. The UI always shows a
badge. Missing data is shown as missing — never interpolated or synthesised.

| Asset class | Recommended start (free) | Upgrade path | Notes |
|---|---|---|---|
| **Forex** | **OANDA v20** practice account: streaming bid/ask, historical candles 5s→monthly, free | OANDA live account (same API) | Best free FX source. Real broker prices. CFD indices/metals/energy are available only outside the US — **depends on your country**. |
| **US stocks & ETFs** | **Alpaca** Basic: IEX real-time + SIP 15-min delayed, ~200 req/min, plus a Benzinga news feed | Massive (ex-Polygon) Starter $29/mo (delayed, deep history) → Advanced $199/mo (real-time) *(unverified)*; Alpaca Algo Trader Plus $99/mo (pricing card recently changed to "contact sales" *(unverified)*) | IEX is ~2–3% of volume: prices are real, volumes understate total market. Labelled as such. |
| **Crypto** | **Coinbase / Kraken public WebSocket + REST** via `ccxt` 4.5 (no key needed) | — | Free, real-time, exchange-specific prices (labelled per venue). |
| **Futures & commodities** | No legitimate free real-time CME source. Start with: ETF proxies (USO, UNG, GLD, SLV…) labelled **"proxy"**, OANDA CFDs (non-US), EIA daily spot prices | **Databento** CME Globex subscription, ~$199/mo after the June 2026 change *(unverified tier)*; historical CME data pay-as-you-go from ~$0.50/GB | Databento is the cleanest legitimate CME source. Required for true futures charts. |
| **Indices** | ETF proxies (SPY, QQQ, DIA, IWM) or OANDA index CFDs | Massive Indices add-on *(unverified price)* | Real-time index values carry exchange licence fees. |
| **Macro / fundamentals** | **FRED** (rates, yields, broad dollar index), **EIA API v2** (weekly natural-gas storage, crude inventories, Henry Hub), **CFTC COT** | — | All free with a registered key. FRED/EIA terms to be confirmed before launch. |
| **Weather** | **NOAA / NWS** (public domain), **Open-Meteo** (free for non-commercial use — terms to confirm) | — | Heating/cooling degree days for gas & power; storm data for airlines/transport. |
| **Economic calendar** | FRED release calendar + official BLS/BEA/Fed schedules | Finnhub/Trading Economics paid calendar | No reliable free consensus-forecast source; "consensus" fields will be shown as unavailable rather than invented. |
| **News** | Alpaca news (Benzinga), Finnhub free tier (60 req/min), official RSS (EIA, Fed, BLS) | Finnhub paid ~$50/mo *(unverified)* | Headlines are linked, not republished in full, to respect licences. |

Twelve Data and Tiingo were evaluated as all-in-one alternatives; they are reasonable
backups, but OANDA (FX) + Alpaca (equities) + exchange feeds (crypto) give better
free-tier quality per asset class. Each provider gets its own adapter, so swapping is cheap.

### Estimated monthly costs

| Tier | What you get | Data | Hosting | Total |
|---|---|---|---|---|
| **0 — Free (recommended start)** | Live FX, live crypto, live IEX + delayed SIP US equities, ETF proxies for commodities/indices, full macro, news | $0 | $0 (local Docker) | **$0** |
| **1 — Better equities** | + full-market delayed equities and deep history (Massive Starter) | ~$29 | $0–12 (small VPS) | **~$30–40** |
| **2 — Real futures** | + live CME futures (Databento) | ~$230 | ~$12–25 | **~$240–255** |
| **3 — Full real-time** | + real-time consolidated equities (Massive Advanced) | ~$430 | ~$25 | **~$455** |

No paid service will be enabled without your explicit approval.

## 4. Technology stack

| Concern | Choice | Why |
|---|---|---|
| Frontend | **React 19 + TypeScript + Vite** SPA, Tailwind, TanStack Query, Zustand | A terminal is fully client-rendered and real-time; Next.js's SSR/SEO adds complexity with no benefit here. (Next.js 16 remains an option if you prefer it.) |
| Charts | Lightweight Charts 5.4 + our own primitives | See §2 |
| Backend | **Python 3.13 + FastAPI**, Pydantic v2, SQLAlchemy 2 / asyncpg | Best ecosystem for quant work (numpy/pandas/polars); typed contracts |
| Real-time | FastAPI WebSocket gateway, Redis pub/sub fan-out | One upstream subscription per symbol, many browser clients |
| Database | **PostgreSQL 16 + TimescaleDB** (candles as hypertables) | Time-series compression and continuous aggregates (1m → 5m/15m/1h/4h/1D) |
| Cache / limits | **Redis 7**: quote cache, token-bucket rate limiting, job queue | |
| Workers | Separate Python worker process (ingestion, alert evaluation, pattern scans) | Keeps the API responsive |
| Tests | pytest + Hypothesis (property tests for TA & risk), Vitest, Playwright (E2E + screenshots) | |
| Dev/deploy | Docker Compose; GitHub Actions CI | Reproducible |
| Mobile later | Shared OpenAPI-generated TS client → React Native app | Backend is already the source of truth |

**Shape: modular monolith**, not microservices. One backend codebase with hard module
boundaries enforced by import rules (`import-linter`), so modules can be split out later
without a rewrite.

## 5. System architecture

```
 Browser (React SPA)                                     
   Charts · Markets · Heatmaps · Screener · News · Paper · Journal · Settings
        │ REST (OpenAPI)        │ WebSocket (quotes, candles, alerts, fills)
        ▼                       ▼
 ┌──────────────────────── FastAPI backend ─────────────────────────┐
 │ api/        HTTP + WS gateway, auth (single-user, session token) │
 │ marketdata/ ProviderAdapter interface ─ oanda · alpaca · massive │
 │             · databento · ccxt(coinbase/kraken) · fred · eia ·   │
 │             noaa · finnhub     + cache, rate limiter, reconnect  │
 │ ta/         pure functions: indicators + SMC pattern detectors   │
 │ intel/      relationship graph, correlation/lead-lag,            │
 │             cross-market confirmation engine                     │
 │ news/       news + economic calendar aggregation                 │
 │ risk/       pre-trade checks, limits, lockout state              │
 │ execution/  BrokerAdapter interface ─ PaperBroker (only impl.)   │
 │ journal/    trades, notes, tags, screenshots, statistics         │
 │ persistence/ repositories (Postgres/Timescale), migrations       │
 └───────────────┬──────────────────────────┬───────────────────────┘
                 ▼                          ▼
          PostgreSQL+Timescale            Redis
                 ▲
          worker/ (ingestion, alert evaluation, scheduled scans)
```

**Dependency rules** (enforced in CI):
- `ta/` and `intel/` are pure: no I/O, no imports from `execution/` or `risk/`.
- `execution/` can only be called through `risk/` — there is no code path that places an order without passing risk checks.
- Provider credentials live only in backend environment variables / Docker secrets; the frontend never receives them. CI runs a secret scan on the built bundle (and REA's release-exposure audit when available).

### 5.1 Provider adapter contract

```python
class MarketDataProvider(Protocol):
    id: str
    capabilities: set[Capability]          # CANDLES, QUOTES, BID_ASK, STREAM, NEWS, CALENDAR, STATUS
    async def get_candles(self, symbol: Instrument, tf: Timeframe, start, end) -> CandleSeries
    async def stream_quotes(self, symbols) -> AsyncIterator[Quote]
    async def market_status(self, venue) -> MarketStatus
# Every Candle/Quote: source, feed_class, delay_seconds, as_of
```

Shared infrastructure: per-provider token-bucket limiter, response cache (Redis, TTL by
timeframe), exponential back-off reconnect with jitter, gap detection that marks
missing bars rather than filling them, and health status shown in the UI.

Symbol model: canonical `Instrument` (asset class, base/quote, exchange, contract month)
mapped per provider (`EUR_USD` on OANDA, `EUR/USD` on Twelve Data, `NGF7` on Databento).

### 5.2 Technical-analysis engine

Every module is a pure function `detect(candles, params) -> list[Detection]`, tested
independently with hand-built fixtures and property tests.

```json
{
  "id": "fvg:EUR_USD:15m:2026-12-12T14:30Z",
  "type": "fair_value_gap",
  "symbol": "EUR_USD", "timeframe": "15m",
  "detected_at": "2026-12-12T14:45:00Z",
  "bar_index_range": [1203, 1205],
  "levels": {"top": 1.05432, "bottom": 1.05390},
  "direction": "bullish",
  "status": "unconfirmed | confirmed | mitigated | invalidated",
  "invalidation": "Close below 1.05390 on 15m",
  "params": {"min_gap_atr": 0.25},
  "explanation": "Candle 1204 low > candle 1202 high by 4.2 pips (0.31 ATR)",
  "data_feed": {"source": "oanda", "feed_class": "live"},
  "disclaimer": "Pattern detection, not a trading signal."
}
```

Modules: SMA/EMA, RSI, MACD, ATR, volume profile & relative volume, swing points,
BOS, CHoCH, fair value gaps, order blocks, liquidity sweeps, equal highs/lows,
support/resistance clustering, Fibonacci retracements, opening-range breakout
(session-aware per asset class). Default scan timeframes: **15m, 30m, 4h**.
All parameters are visible and versioned, so every detection is reproducible from stored candles.

### 5.3 Cross-market intelligence & confirmation engine

1. **Relationship graph** (versioned YAML, reviewable): each edge records the two markets,
   the hypothesised mechanism, the expected sign, and an *independence group*.
   Seed edges: NG futures ↔ gas producers (EQT, RRC, AR); WTI ↔ XLE/XOP; gold ↔ broad USD
   index; USD index ↔ EUR/USD, USD/JPY, GBP/USD; 2y/10y yields ↔ XLF/KRE and growth
   equities; HDD/CDD weather anomalies ↔ natural gas; jet fuel/crude ↔ airlines (JETS);
   diesel ↔ transports (IYT).
2. **Statistics** per edge and window: rolling correlation (on returns, not prices),
   rolling beta, lead/lag cross-correlation, sample size, and a stability score.
   Every figure reports its *n* and window.
3. **Confirmation logic**: primary signal → secondary market. If they agree, report
   agreement with its statistical basis. If they disagree, select a third source from a
   **different independence group** (UNG cannot confirm NG futures, since it holds them).
   Candidates: EIA storage surprise, COT positioning, weather anomaly, related spread.
4. **Output states:** `agree`, `disagree`, `mixed`, `missing_data`, `insufficient_evidence`,
   each with a list of confidence limitations (e.g. "correlation unstable over last 60 days",
   "EIA data is weekly; last release 6 days old", "equity prices are IEX-only").
   If no independent third source has data, the result is `insufficient_evidence`; the
   engine never manufactures confirmation.

### 5.4 Paper execution & risk

```python
class Broker(Protocol):               # broker-independent
    async def submit(self, order: OrderRequest) -> OrderAck
    async def cancel(self, order_id) -> None
    async def positions(self) -> list[Position]
    async def account(self) -> AccountState
```

- **PaperBroker** is the only implementation. Fills come from the *real* incoming quote
  stream (bid/ask where available, otherwise last price plus a configurable spread/slippage
  model, labelled). Supports market, limit, stop, stop-limit, attached SL/TP (OCO brackets),
  partial closes, realized/unrealized P&L, equity curve and statistics (win rate,
  expectancy, profit factor, max drawdown, R-multiples).
- **Risk engine** (server-side, inside the order path): max risk % per trade, max daily
  loss, max open positions, mandatory stop-loss, exposure caps per asset class,
  position-size calculator (risk $ ÷ stop distance × contract value). Breaching a hard limit
  writes a persisted **lockout** that lasts until the next session reset; the UI cannot
  override it. Every decision is written to an append-only audit log.
- **Live trading:** not built. No live broker adapter exists in the codebase. A future
  live adapter would be a separate, explicitly approved project with its own independent
  risk controls and kill switch.

### 5.5 Core data model (PostgreSQL)

`instruments`, `provider_symbols`, `candles` (hypertable: instrument, tf, ts, OHLCV,
source, feed_class), `detections`, `alerts`, `chart_layouts` (JSON: panes, symbols,
indicators, drawings), `drawings`, `watchlists`, `paper_accounts`, `orders`, `fills`,
`positions`, `risk_settings`, `risk_events`, `lockouts`, `journal_entries`,
`relationship_edges`, `confirmation_runs`, `audit_log`.

## 6. Milestone plan

Every milestone ends with: automated tests run and passing, a WORKS / DOESN'T-WORK /
MOCKED list in `docs/STATUS.md`, Playwright screenshots, and an updated remaining-work list.

| # | Milestone | Deliverable & acceptance criteria |
|---|---|---|
| 1 | Research & spec | This document. **Gate: your approval.** |
| 2 | Foundation | Monorepo, Docker Compose (Postgres+Timescale, Redis, API, worker, web), migrations, single-user auth, dark app shell with all 9 nav sections, dashboard wired to the real backend health check, CI. |
| 3 | Market data & charting | OANDA, Alpaca, ccxt and FRED adapters with real data; caching, rate limits, reconnect; candle ingestion; chart with all 8 timeframes, zoom/pan, crosshair, volume, multi-layout (1/2/4 panes), saved layouts, price alerts; feed-class badges. |
| 4 | TA & drawing tools | All §5.2 modules with fixture tests; overlays on charts; detections panel with explanations; drawing tools (trendline, ray, rectangle, Fibonacci, measure) persisted per layout. |
| 5 | Heatmaps, screener, intelligence | Squarified heatmap with all 7 sort/group modes and click-to-chart; screener on stored data and detections; relationship graph, correlation views, confirmation engine; EIA/NOAA/COT adapters; news + calendar. |
| 6 | Paper trading, risk, journal | PaperBroker, all order types, SL/TP, P&L, equity curve, stats; backend risk engine with lockout; journal with tags/notes/screenshots. |
| 7 | Hardening | Security review, secret/bundle-exposure audit, load test of the WebSocket fan-out, performance budgets, backups, deployment guide (local + VPS). |

Rough effort: M2 1 session, M3 2 sessions, M4 2 sessions, M5 2 sessions, M6 2 sessions, M7 1 session.

## 7. Risks & open questions

1. **Your country/jurisdiction**: determines OANDA CFD availability (indices/commodities)
   and the broker options for any future live integration.
2. **Futures data**: legitimate live CME data costs real money (~$200/mo). Until then, futures
   and commodities are shown as labelled proxies or delayed/EOD data.
3. **IEX-only equity volume** understates market volume; heatmap "volume" sorting for
   equities needs SIP data (Tier 1+) to be meaningful.
4. **Economic consensus forecasts** are not freely available; those fields will be empty.
5. **Vendor terms**: most free tiers are for personal, non-redistributed use. TraderView
   stays single-user and private; it must not be exposed publicly with vendor data.
