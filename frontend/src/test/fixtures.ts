import type { Instrument, Meta, Provider, SystemStatus } from "../api/types";

export const meta: Meta = {
  asset_classes: [
    { id: "forex", label: "Forex" }, { id: "stock", label: "Stocks" }, { id: "etf", label: "ETFs" },
    { id: "future", label: "Futures" }, { id: "commodity", label: "Commodities" },
    { id: "index", label: "Indices" }, { id: "crypto", label: "Crypto" },
  ],
  timeframes: ["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W"],
  preferred_timeframes: ["15m", "30m", "4h"],
  feed_classes: [
    { id: "realtime", description: "rt" }, { id: "delayed", description: "dl" },
    { id: "historical", description: "hi" }, { id: "simulated", description: "sim" },
  ],
};

export const status: SystemStatus = {
  server_time: "2026-12-12T16:00:00Z",
  api: { ok: true, version: "0.2.0", uptime_s: 12, websocket_clients: 1 },
  database: { ok: true, latency_ms: 0.5, migration: "0001_foundation", timescaledb: false, instruments: 66 },
  redis: { ok: true, latency_ms: 0.2 },
  worker: { ok: false, error: "no heartbeat" },
  execution: { mode: "paper", live_trading_available: false },
};

const inst = (symbol: string, asset_class: Instrument["asset_class"], best: Instrument["coverage"]["best_feed_when_ready"]): Instrument => ({
  symbol, name: symbol, asset_class, currency: "USD", exchange: null, sector: null, proxies: [], note: null,
  coverage: { sources: [], best_feed_when_ready: best, available_now: false, summary: "" },
});

export const instruments: Instrument[] = [
  inst("EUR/USD", "forex", "realtime"), inst("AAPL", "stock", "realtime"), inst("SPY", "etf", "realtime"),
  inst("ES1!", "future", null), inst("NATGAS", "commodity", "historical"), inst("SPX", "index", "historical"),
  inst("BTC/USD", "crypto", "realtime"),
];

export const providers: Provider[] = [
  { id: "oanda", name: "OANDA v20", website: "https://x", cost_tier: "free", status: "not_implemented",
    credentials_configured: false, credential_settings: ["TV_OANDA_API_TOKEN"], implemented_in: "M3",
    capabilities: [], coverage: [], terms_note: "" },
  { id: "databento", name: "Databento", website: "https://x", cost_tier: "paid", status: "disabled_paid",
    credentials_configured: false, credential_settings: ["TV_DATABENTO_API_KEY"], implemented_in: "on approval",
    capabilities: [], coverage: [], terms_note: "" },
];

export function mockFetch(routes: Record<string, unknown>) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).split("?")[0]!;
    if (!(path in routes)) return new Response("{}", { status: 404 });
    return new Response(JSON.stringify(routes[path]), { status: 200, headers: { "Content-Type": "application/json" } });
  });
}
