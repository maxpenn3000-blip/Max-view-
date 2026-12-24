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
  /** "tug" shows the Tug-of-War view instead of the candlestick chart (same data). */
  view?: "candles" | "tug";
  /** Manual Entry / Stop-loss / Take-profit levels shown on the Tug-of-War track. */
  levels?: { entry?: number | null; stop?: number | null; target?: number | null };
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

export interface SnapshotMetrics {
  bars: number;
  last?: number; last_time?: string; last_bar_complete?: boolean;
  chg_1d?: number | null; chg_1w?: number | null; chg_1m?: number | null;
  rsi14?: number | null; dist_sma50?: number | null; dist_sma200?: number | null;
  atr_pct?: number | null; high_20d?: number; low_20d?: number; from_high_20d?: number | null;
  new_high_20d?: boolean; new_low_20d?: boolean; rvol?: number | null; dollar_volume?: number | null;
}
export interface RecentDetection {
  id: string; timeframe: Timeframe; kind: string; direction: "bullish" | "bearish" | "neutral";
  status: DetectionStatus; detected_at: string;
}
export interface SnapshotRow {
  symbol: string; name: string; asset_class: AssetClass; sector: string | null; proxies: string[];
  status: "ok" | "pending" | "no_source" | "error";
  reason?: string; computed_at?: string; kind?: "candles" | "line";
  provenance?: Provenance; metrics?: SnapshotMetrics; recent?: RecentDetection[];
}
export interface SnapshotsPayload {
  meta: { finished_at: string; duration_s: number; scanned: number; ok: number; errors: number } | null;
  rows: SnapshotRow[];
}

export interface PairStats {
  n: number; window_start: string | null; window_end: string | null;
  correlation: number | null; beta: number | null; lead_lag: number; lead_lag_corr: number | null;
  chunk_correlations: (number | null)[]; stable: boolean;
}
export type EvidenceState = "agree" | "disagree" | "neutral" | "not_holding" | "insufficient_data" | "missing_data";
export interface Evidence {
  symbol: string; group: string; expected_sign: number; mechanism: string; state: EvidenceState;
  note: string; feed_class: FeedClass | null; source: string | null; stats: PairStats | null;
  move_return: number | null; move_z: number | null; limitations: string[]; counted: boolean;
}
export type ConfirmationState = "agree" | "disagree" | "mixed" | "missing_data" | "insufficient_evidence";
export interface ConfirmationPayload {
  symbol: string; timeframe: Timeframe; direction: "bullish" | "bearish" | "neutral"; as_of: string;
  state: ConfirmationState; summary: string; evidence: Evidence[]; limitations: string[];
  params: Record<string, number>; graph_version: string; engine_version: string; disclaimer: string;
  run_id: number; created_at: string; detection_id: string | null;
}

export interface NewsItem {
  id: string; source: string; publisher: string | null; published_at: string; headline: string;
  summary: string | null; url: string; author: string | null; symbols: string[]; categories: string[];
  fetched_at: string;
}
export interface NewsSource {
  id: string; name: string; kind: "api" | "rss"; enabled: boolean; reason: string | null; url: string | null;
  last_poll: { polled_at: string; ok: boolean; error: string | null; fetched: number; inserted: number } | null;
}

// ---------------------------------------------------------------- paper trading (M6)
export type Dec = string; // decimals travel as strings: never rounded by JSON
export type OrderSide = "buy" | "sell";
export type OrderType = "market" | "limit" | "stop" | "stop_limit";

export interface RiskCheck {
  name: string;
  passed: boolean;
  message: string;
  value: string | null;
  limit: string | null;
}

export interface PaperOrder {
  id: string;
  symbol: string;
  side: OrderSide;
  type: OrderType;
  role: "entry" | "stop_loss" | "take_profit" | "close";
  qty: Dec;
  limit_price: Dec | null;
  stop_price: Dec | null;
  armed: boolean;
  stop_loss: Dec | null;
  take_profit: Dec | null;
  /** Trailing stop: on a stop-loss its own trail; on an entry, the trail its stop-loss gets. */
  trailing: TrailingStop | null;
  position_id: string | null;
  status: "working" | "filled" | "cancelled" | "rejected";
  reason: string | null;
  detection_id: string | null;
  note: string | null;
  created_at: string;
  updated_at: string;
  filled_at: string | null;
}

export interface PaperPosition {
  id: string;
  symbol: string;
  asset_class: string;
  side: "long" | "short";
  qty: Dec;
  initial_qty: Dec;
  entry_price: Dec;
  avg_exit: Dec | null;
  multiplier: Dec;
  currency: string;
  initial_stop: Dec | null;
  initial_risk: Dec | null;
  realized_pnl: Dec;
  fees: Dec;
  net_pnl: Dec;
  r_multiple: Dec | null;
  status: "open" | "closed";
  opened_at: string;
  closed_at: string | null;
  detection_id: string | null;
  note: string | null;
  // live (open positions in the account payload only)
  mark?: Dec;
  mark_at?: string;
  mark_source?: string;
  mark_stale?: boolean;
  fx?: Dec;
  fx_basis?: "live" | "entry";
  unrealized?: Dec;
  notional?: Dec;
  open_r?: Dec | null;
  stop_loss?: Dec | null;
  stop_loss_order?: string | null;
  trailing_stop?: TrailingStop | null;
  take_profit?: Dec | null;
  take_profit_order?: string | null;
}

export interface RiskSettingsValues {
  max_risk_per_trade_pct: Dec;
  max_daily_loss_pct: Dec;
  max_open_positions: number;
  require_stop_loss: boolean;
  max_exposure_pct: Record<string, Dec>;
  allow_delayed_quotes: boolean;
  max_quote_age_seconds: number;
  slippage_bps: Dec;
  model_spread_bps: Dec;
  fee_bps: Dec;
  session_reset: string;
  session_timezone: string;
}

export interface RiskSettingsPayload {
  values: RiskSettingsValues;
  pending: Partial<RiskSettingsValues> | null;
  pending_from: string | null;
  defaults: RiskSettingsValues;
}

export interface PaperAccountPayload {
  execution: { mode: "paper"; live_trading_available: false };
  account: { id: number; currency: string; starting_balance: Dec; cash: Dec; unrealized: Dec;
             equity: Dec; created_at: string };
  valuation_note: string | null;
  stale_marks: string[];
  exposure: Record<string, Dec>;
  open_count: number;
  session: { start: string; end: string; start_equity: Dec; recorded: boolean; loss: Dec;
             loss_limit: Dec; realized: Dec };
  lockout: { reason: "daily_loss" | "self"; message: string; created_at: string; until: string } | null;
  settings: RiskSettingsPayload;
  positions: PaperPosition[];
}

export interface OrderResult {
  ok: boolean;
  message: string;
  checks: RiskCheck[];
  duplicate: boolean;
  order: PaperOrder | null;
  position: PaperPosition | null;
}

export interface PaperFill {
  id: number;
  order_id: string;
  position_id: string;
  symbol: string;
  side: OrderSide;
  qty: Dec;
  price: Dec;
  fee: Dec;
  fx_rate: Dec;
  realized_pnl: Dec | null;
  ts: string;
  basis: "quoted" | "modelled";
  slippage_bps: Dec;
  quote: { bid: Dec | null; ask: Dec | null; last: Dec | null; source: string;
           feed_class: string; as_of: string };
}

export interface RiskEventRow {
  id: number;
  ts: string;
  kind: string;
  accepted: boolean | null;
  symbol: string | null;
  order_id: string | null;
  message: string;
  checks: RiskCheck[];
  detail: Record<string, unknown>;
}

export interface EquityPoint { ts: string; equity: Dec; cash: Dec; unrealized: Dec; stale_marks: number }

export interface PaperStats {
  trades: number; wins: number; losses: number; breakeven: number;
  win_rate: Dec | null; net_pnl: Dec; gross_profit: Dec; gross_loss: Dec;
  avg_win: Dec | null; avg_loss: Dec | null; expectancy: Dec | null; profit_factor: Dec | null;
  avg_r: Dec | null; r_trades: number; largest_win: Dec | null; largest_loss: Dec | null;
  max_drawdown: Dec; max_drawdown_pct: Dec | null; longest_losing_streak: number;
}

export interface TrailingStop {
  kind: "amount" | "percent";
  value: Dec;
  /** Best exit price seen since the trail started (highest bid long / lowest ask short). */
  best_price: Dec | null;
}

export interface SizeSuggestion {
  qty: Dec; risk_budget: Dec; risk_at_qty: Dec; per_unit_risk: Dec; notional: Dec; note: string;
  entry: Dec; stop: Dec; risk_pct: Dec; equity: Dec; fx: Dec; multiplier: Dec; qty_step: Dec;
}

export interface JournalImage { id: string; size: number; content_type: string; caption: string | null;
  created_at?: string; url: string }

export interface JournalEntry {
  id: number;
  position_id: string | null;
  title: string;
  body: string;
  setup: string | null;
  tags: string[];
  rating: number | null;
  created_at: string;
  updated_at: string;
  images: JournalImage[];
}

export interface JournalPayload {
  trades: { position: PaperPosition; entry: JournalEntry | null }[];
  notes: JournalEntry[];
}

export interface GroupStats { group: string; trades: number; win_rate: Dec | null; net_pnl: Dec;
  expectancy: Dec | null; profit_factor: Dec | null; avg_r: Dec | null; best: Dec | null }
