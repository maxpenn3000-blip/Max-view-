export type FeedClass = "realtime" | "delayed" | "historical" | "simulated";
export type AssetClass = "forex" | "stock" | "etf" | "future" | "commodity" | "index" | "crypto";
export type AdapterStatus = "ready" | "needs_credentials" | "not_implemented" | "disabled_paid";

export interface ComponentCheck {
  ok: boolean;
  error?: string;
  latency_ms?: number;
}

export interface SystemStatus {
  server_time: string;
  api: { ok: boolean; version: string; uptime_s: number; websocket_clients: number };
  database: ComponentCheck & { migration?: string; timescaledb?: boolean; instruments?: number };
  redis: ComponentCheck;
  worker: ComponentCheck & { last_heartbeat_age_s?: number; seq?: number; version?: string };
  execution: { mode: "paper"; live_trading_available: false };
}

export interface Meta {
  asset_classes: { id: AssetClass; label: string }[];
  timeframes: string[];
  preferred_timeframes: string[];
  feed_classes: { id: FeedClass; description: string }[];
}

export interface Coverage {
  sources: {
    provider: string;
    provider_symbol: string;
    status: AdapterStatus;
    feed_classes: FeedClass[];
    note: string | null;
  }[];
  best_feed_when_ready: FeedClass | null;
  available_now: boolean;
  summary: string;
}

export interface Instrument {
  symbol: string;
  name: string;
  asset_class: AssetClass;
  currency: string;
  exchange: string | null;
  sector: string | null;
  proxies: string[];
  note: string | null;
  coverage: Coverage;
}

export interface Provider {
  id: string;
  name: string;
  website: string;
  cost_tier: "free" | "paid";
  status: AdapterStatus;
  credentials_configured: boolean;
  credential_settings: string[];
  implemented_in: string;
  capabilities: string[];
  coverage: { asset_class: AssetClass; feed_classes: FeedClass[]; delay_seconds: number; note: string | null }[];
  terms_note: string;
}
