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

export type Timeframe = "1m" | "5m" | "15m" | "30m" | "1h" | "4h" | "1D" | "1W";
export const TIMEFRAMES: Timeframe[] = ["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W"];

export interface Provenance {
  source: string;
  feed_class: FeedClass;
  delay_seconds: number;
  as_of: string;
  note: string | null;
}

export interface ApiCandle { t: number; o: string; h: string; l: string; c: string; v: string | null; complete: boolean }

export interface ChartPayload {
  symbol: string;
  timeframe: Timeframe;
  kind: "candles" | "line" | "unavailable";
  source?: string;
  provenance?: Provenance;
  derived_from?: Timeframe | null;
  candles: ApiCandle[];
  points: { t: number; v: string }[];
  gaps?: [string, string][];
  notes?: string[];
  attempts?: { source: string; error: string }[];
  reason?: string;
  mapped_sources?: string[];
  proxies?: string[];
}

export interface PriceAlert {
  id: number;
  symbol: string;
  direction: "above" | "below";
  price: string;
  note: string | null;
  status: "active" | "triggered" | "cancelled";
  created_at: string;
  triggered_at: string | null;
  trigger_price: string | null;
  trigger_source: string | null;
  trigger_feed_class: string | null;
}

export interface PaneConfig {
  symbol: string;
  timeframe: Timeframe;
  indicators: Record<string, unknown>[];
  drawings: Record<string, unknown>[];
}

export type Grid = "1x1" | "1x2" | "2x1" | "2x2" | "1x3" | "3x1";

export interface LayoutConfig {
  grid: Grid;
  panes: PaneConfig[];
  sync_crosshair: boolean;
  sync_timeframe: boolean;
}

export interface SavedLayout {
  id: string;
  name: string;
  config: LayoutConfig;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}
