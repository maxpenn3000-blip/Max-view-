import type { SnapshotMetrics, SnapshotRow } from "../api/types";

/** Colour scales (validated reference palette, dark surface): diverging blue <-> grey <-> red,
 *  sequential single-hue blue. Tile text always carries the value, so colour is never alone. */
const NEG = ["#383838", "#5e3a3c", "#8a3f41", "#b84445", "#eb6263"]; // grey -> red
const POS = ["#383838", "#2b4a73", "#1f5aa6", "#2b78d6", "#519ced"]; // grey -> blue
const SEQ = ["#1d2a3a", "#0f4a96", "#1b64be", "#338ced", "#84b9f3"];

export type ColorMetric = "chg_1d" | "chg_1w" | "chg_1m" | "rsi14" | "rvol" | "dist_sma200" | "atr_pct";
export interface MetricDef {
  id: ColorMetric; label: string; unit: string;
  kind: "diverging" | "sequential"; center: number; span: number; // value at full colour = center ± span
  get: (m: SnapshotMetrics) => number | null | undefined;
  fmt: (v: number) => string; help: string;
}
const pct = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
export const METRICS: MetricDef[] = [
  { id: "chg_1d", label: "1D change", unit: "%", kind: "diverging", center: 0, span: 3, get: (m) => m.chg_1d, fmt: pct,
    help: "Last daily close vs the previous one (the last bar may still be forming)." },
  { id: "chg_1w", label: "1W change", unit: "%", kind: "diverging", center: 0, span: 6, get: (m) => m.chg_1w, fmt: pct,
    help: "Last close vs the last close at least 7 days earlier." },
  { id: "chg_1m", label: "1M change", unit: "%", kind: "diverging", center: 0, span: 12, get: (m) => m.chg_1m, fmt: pct,
    help: "Last close vs the last close at least 30 days earlier." },
  { id: "rsi14", label: "RSI 14 (daily)", unit: "", kind: "diverging", center: 50, span: 25, get: (m) => m.rsi14,
    fmt: (v) => v.toFixed(1), help: "Wilder RSI on daily closes; grey at 50." },
  { id: "rvol", label: "Relative volume", unit: "×", kind: "sequential", center: 0, span: 3, get: (m) => m.rvol,
    fmt: (v) => `${v.toFixed(2)}×`, help: "Last day's volume / 20-day average. Needs volume data." },
  { id: "dist_sma200", label: "vs 200D average", unit: "%", kind: "diverging", center: 0, span: 15,
    get: (m) => m.dist_sma200, fmt: pct, help: "Distance of the last close from its 200-day simple average." },
  { id: "atr_pct", label: "ATR % (volatility)", unit: "%", kind: "sequential", center: 0, span: 6, get: (m) => m.atr_pct,
    fmt: (v) => `${v.toFixed(2)}%`, help: "14-day ATR as % of price. Needs OHLC data." },
];
export const metricDef = (id: ColorMetric) => METRICS.find((m) => m.id === id)!;

export const NO_DATA = "#1a2029";
export function colorFor(v: number | null | undefined, d: MetricDef): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return NO_DATA;
  if (d.kind === "sequential") {
    const r = Math.max(0, Math.min(1, (v - d.center) / d.span));
    return SEQ[Math.round(r * (SEQ.length - 1))]!;
  }
  const r = Math.max(-1, Math.min(1, (v - d.center) / d.span));
  const ramp = r >= 0 ? POS : NEG;
  return ramp[Math.round(Math.abs(r) * (ramp.length - 1))]!;
}
export const legendStops = (d: MetricDef) => (d.kind === "sequential" ? SEQ : [...NEG].reverse().concat(POS.slice(1)));

export type GroupBy = "asset_class" | "sector";
export type SizeBy = "equal" | "dollar_volume";
const CLASS_LABEL: Record<string, string> = {
  forex: "Forex", stock: "Stocks", etf: "ETFs", future: "Futures", commodity: "Commodities",
  index: "Indices", crypto: "Crypto",
};
export function groupKey(r: SnapshotRow, by: GroupBy): string {
  if (by === "sector") return r.sector ?? `${CLASS_LABEL[r.asset_class] ?? r.asset_class} (no sector)`;
  return CLASS_LABEL[r.asset_class] ?? r.asset_class;
}

/** Tile weights. With $-volume sizing, rows without volume get the median weight and are flagged. */
export function weights(rows: SnapshotRow[], by: SizeBy): Map<string, { w: number; estimated: boolean }> {
  const out = new Map<string, { w: number; estimated: boolean }>();
  if (by === "equal") { rows.forEach((r) => out.set(r.symbol, { w: 1, estimated: false })); return out; }
  const vols = rows.map((r) => r.metrics?.dollar_volume).filter((v): v is number => !!v && v > 0).sort((a, b) => a - b);
  const median = vols.length ? vols[Math.floor(vols.length / 2)]! : 1;
  // Square root keeps a $50B/day ETF from swallowing everything while preserving order.
  rows.forEach((r) => {
    const v = r.metrics?.dollar_volume;
    out.set(r.symbol, v && v > 0 ? { w: Math.sqrt(v), estimated: false } : { w: Math.sqrt(median), estimated: true });
  });
  return out;
}
