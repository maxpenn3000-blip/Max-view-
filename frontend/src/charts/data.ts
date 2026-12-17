import type { ApiCandle, Grid, LayoutConfig, PaneConfig, Timeframe } from "../api/types";

export interface Bar { time: number; open: number; high: number; low: number; close: number }
export interface VolBar { time: number; value: number; color: string }

export const UP = "#3fb68b";
export const DOWN = "#ef5a6f";

export const GRID_PANES: Record<Grid, number> = { "1x1": 1, "1x2": 2, "2x1": 2, "2x2": 4, "1x3": 3, "3x1": 3 };

const TF_SECONDS: Record<Timeframe, number> = {
  "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1D": 86400, "1W": 604800,
};

export function tfSeconds(tf: Timeframe) {
  return TF_SECONDS[tf];
}

/** How often to refetch bars so the forming bar stays current (vendor bars, not ticks). */
export function refetchMs(tf: Timeframe) {
  return TF_SECONDS[tf] <= 3600 ? 15_000 : 60_000;
}

export function toBars(candles: ApiCandle[]): { bars: Bar[]; volume: VolBar[] | null } {
  const bars = candles.map((c) => ({
    time: c.t, open: Number(c.o), high: Number(c.h), low: Number(c.l), close: Number(c.c),
  }));
  // Volume is shown only when the source reports it for every bar; never partially invented.
  const hasVolume = candles.length > 0 && candles.every((c) => c.v !== null);
  const volume = hasVolume
    ? candles.map((c) => ({
      time: c.t, value: Number(c.v), color: Number(c.c) >= Number(c.o) ? `${UP}66` : `${DOWN}66`,
    }))
    : null;
  return { bars, volume };
}

/** Bar visible at a given time (the one whose open time is <= t), for crosshair sync. */
export function barAt(bars: { time: number }[], t: number): number {
  let lo = 0;
  let hi = bars.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (bars[mid]!.time <= t) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}

/** Resize a layout's panes to a grid, keeping existing panes and cloning the last one. */
export function applyGrid(cfg: LayoutConfig, grid: Grid): LayoutConfig {
  const n = GRID_PANES[grid];
  const panes: PaneConfig[] = cfg.panes.slice(0, n);
  while (panes.length < n) {
    const last = panes[panes.length - 1] ?? { symbol: "BTC/USD", timeframe: "15m", indicators: [], drawings: [] };
    panes.push({ ...last, indicators: [], drawings: [] });
  }
  return { ...cfg, grid, panes };
}

export const DEFAULT_LAYOUT: LayoutConfig = {
  grid: "1x1",
  panes: [{ symbol: "BTC/USD", timeframe: "15m", indicators: [], drawings: [] }],
  sync_crosshair: true,
  sync_timeframe: false,
};

export function fmtPrice(v: string | number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return "—";
  const digits = Math.abs(n) >= 1000 ? 2 : Math.abs(n) >= 10 ? 3 : Math.abs(n) >= 1 ? 5 : 6;
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: digits });
}
