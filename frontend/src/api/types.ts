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

export type IndicatorType = "sma" | "ema" | "rsi" | "macd" | "atr" | "rvol";
export interface IndicatorConf { type: IndicatorType; period?: number | null; color?: string | null }

export type DrawingType = "trendline" | "ray" | "hline" | "rect" | "fib" | "measure";
/** Anchored in bar time (unix s, may lie beyond the last bar) and price, never in pixels. */
export interface DrawingPoint { t: number; p: string | number }
export interface Drawing { id: string; type: DrawingType; points: DrawingPoint[]; color?: string | null; text?: string | null }

export const ANALYSIS_MODULES = [
  "structure", "order_blocks", "liquidity_sweeps", "fvg", "equal_levels",
  "support_resistance", "fibonacci", "orb", "volume", "swings",
] as const;
export type AnalysisModule = (typeof ANALYSIS_MODULES)[number];
export const DEFAULT_MODULES: AnalysisModule[] = ANALYSIS_MODULES.filter((m) => m !== "swings");
export interface AnalysisConf {
  enabled: boolean; modules: AnalysisModule[]; show_invalidated: boolean;
  /** The chart draws only the latest N detections of each kind (0 = all); the panel lists all. */
  max_per_kind?: number;
}
export const DEFAULT_ANALYSIS: AnalysisConf = { enabled: true, modules: DEFAULT_MODULES, show_invalidated: false, max_per_kind: 3 };

export interface PaneConfig {
  symbol: string;
  timeframe: Timeframe;
  indicators: IndicatorConf[];
  drawings: Drawing[];
  analysis?: AnalysisConf;
}

export type DetectionStatus = "unconfirmed" | "confirmed" | "mitigated" | "invalidated";
export type Direction = "bullish" | "bearish" | "neutral";
export interface StatusEvent { status: DetectionStatus; at: string; price: string | null; note: string }
export interface Detection {
  id: string;
  kind: string;
  symbol: string;
  timeframe: Timeframe;
  direction: Direction;
  formed_at: string;
  detected_at: string;
  bar_range: [string, string];
  levels: Record<string, string>;
  status: DetectionStatus;
  initial_status: DetectionStatus;
  /** Built from the whole window (S/R, Fibonacci): not "known at" any past bar. */
  window_dependent?: boolean;
  history: StatusEvent[];
  invalidation: string;
  invalidation_level: string | null;
  explanation: string;
  params: Record<string, unknown>;
  disclaimer: string;
}

export interface AnalysisPayload {
  symbol: string;
  timeframe: Timeframe;
  kind: "analysis" | "unavailable";
  engine_version: string;
  modules?: string[];
  params?: Record<string, unknown>;
  bars_used?: number;
  last_closed_bar?: string | null;
  provenance?: Provenance;
  indicators: Record<string, Record<string, { t: number; v: number }[]>>;
  detections: Detection[];
  notes?: string[];
  reason?: string;
  disclaimer: string;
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
