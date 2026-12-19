import type { AssetClass, SnapshotMetrics, SnapshotRow, Timeframe } from "../api/types";

export type NumField = "chg_1d" | "chg_1w" | "chg_1m" | "rsi14" | "dist_sma200" | "atr_pct" | "rvol";
export interface Filters {
  q: string;
  classes: AssetClass[]; // empty = all
  withDataOnly: boolean;
  ranges: Partial<Record<NumField, { min?: number; max?: number }>>;
  newHigh: boolean; newLow: boolean;
  det: { kinds: string[]; direction: "any" | "bullish" | "bearish"; timeframes: Timeframe[] } | null;
}
export const EMPTY: Filters = { q: "", classes: [], withDataOnly: false, ranges: {}, newHigh: false, newLow: false, det: null };

const STRUCT = ["break_of_structure", "change_of_character"];
export const PRESETS: { id: string; label: string; help: string; filters: Filters }[] = [
  { id: "bull_struct", label: "Bullish BOS/CHoCH", help: "Bullish break of structure or change of character in the last 3 closed bars (15m/30m/4h)",
    filters: { ...EMPTY, det: { kinds: STRUCT, direction: "bullish", timeframes: [] } } },
  { id: "bear_struct", label: "Bearish BOS/CHoCH", help: "Bearish break of structure or change of character in the last 3 closed bars (15m/30m/4h)",
    filters: { ...EMPTY, det: { kinds: STRUCT, direction: "bearish", timeframes: [] } } },
  { id: "fvg", label: "Fresh FVG", help: "Fair value gap detected in the last 3 closed bars, not invalidated",
    filters: { ...EMPTY, det: { kinds: ["fair_value_gap"], direction: "any", timeframes: [] } } },
  { id: "sweep", label: "Liquidity sweep", help: "Liquidity sweep in the last 3 closed bars",
    filters: { ...EMPTY, det: { kinds: ["liquidity_sweep"], direction: "any", timeframes: [] } } },
  { id: "hi20", label: "New 20D high", help: "Last close above the prior 20 daily highs", filters: { ...EMPTY, newHigh: true } },
  { id: "lo20", label: "New 20D low", help: "Last close below the prior 20 daily lows", filters: { ...EMPTY, newLow: true } },
  { id: "rsi_hi", label: "RSI ≥ 70", help: "Daily RSI 14 at or above 70", filters: { ...EMPTY, ranges: { rsi14: { min: 70 } } } },
  { id: "rsi_lo", label: "RSI ≤ 30", help: "Daily RSI 14 at or below 30", filters: { ...EMPTY, ranges: { rsi14: { max: 30 } } } },
  { id: "rvol", label: "Relative volume ≥ 2", help: "Last day's volume at least twice its 20-day average",
    filters: { ...EMPTY, ranges: { rvol: { min: 2 } } } },
];

export function recentMatches(r: SnapshotRow, det: NonNullable<Filters["det"]>) {
  return (r.recent ?? []).filter((d) =>
    (det.kinds.length === 0 || det.kinds.includes(d.kind))
    && (det.direction === "any" || d.direction === det.direction)
    && (det.timeframes.length === 0 || det.timeframes.includes(d.timeframe)));
}

/** A numeric filter never passes a missing value: no data is not the same as "in range". */
export function applyFilters(rows: SnapshotRow[], f: Filters): SnapshotRow[] {
  const q = f.q.trim().toUpperCase();
  return rows.filter((r) => {
    if (q && !r.symbol.toUpperCase().includes(q) && !r.name.toUpperCase().includes(q)) return false;
    if (f.classes.length && !f.classes.includes(r.asset_class)) return false;
    const m = r.status === "ok" ? r.metrics : undefined;
    if (f.withDataOnly && !m) return false;
    for (const [k, rng] of Object.entries(f.ranges) as [NumField, { min?: number; max?: number }][]) {
      if (rng.min === undefined && rng.max === undefined) continue;
      const v = m?.[k];
      if (v === null || v === undefined) return false;
      if (rng.min !== undefined && v < rng.min) return false;
      if (rng.max !== undefined && v > rng.max) return false;
    }
    if (f.newHigh && !m?.new_high_20d) return false;
    if (f.newLow && !m?.new_low_20d) return false;
    if (f.det && recentMatches(r, f.det).length === 0) return false;
    return true;
  });
}

export type SortKey = "symbol" | "asset_class" | NumField | "last" | "dollar_volume";
/** Missing values always sort last, whatever the direction. */
export function sortRows(rows: SnapshotRow[], key: SortKey, desc: boolean): SnapshotRow[] {
  const val = (r: SnapshotRow): string | number | null => {
    if (key === "symbol" || key === "asset_class") return r[key];
    const v = r.status === "ok" ? r.metrics?.[key as keyof SnapshotMetrics] : undefined;
    return typeof v === "number" ? v : null;
  };
  return [...rows].sort((a, b) => {
    const va = val(a), vb = val(b);
    if (va === null && vb === null) return a.symbol.localeCompare(b.symbol);
    if (va === null) return 1;
    if (vb === null) return -1;
    const c = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb));
    return desc ? -c : c;
  });
}
