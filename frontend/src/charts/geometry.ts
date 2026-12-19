/**
 * Pure helpers for overlays: time <-> logical-index mapping (with extrapolation past the
 * last bar), detection -> shape conversion, drawing -> shape conversion and hit testing.
 * Nothing here touches the chart library, so it is unit-tested directly.
 */
import type { Detection, DetectionStatus, Drawing, DrawingType } from "../api/types";

export const BULL = "#3fb68b";
export const BEAR = "#ef5a6f";
export const NEUTRAL = "#8d9bb0";
export const DRAW = "#4c8dff";

export const FIB_RATIOS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];

// ------------------------------------------------------------------ time mapping
/** Fractional logical index of time `t` given ascending bar open times. Times before the first
 *  or after the last bar are extrapolated by `step`, so drawings may extend into the future. */
export function timeToLogical(times: number[], t: number, step: number): number | null {
  const n = times.length;
  if (n === 0) return null;
  const first = times[0]!;
  const last = times[n - 1]!;
  if (t <= first) return (t - first) / step;
  if (t >= last) return n - 1 + (t - last) / step;
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid]! <= t) lo = mid;
    else hi = mid;
  }
  const a = times[lo]!;
  const b = times[hi]!;
  return lo + (t - a) / (b - a);
}

/** Inverse of timeToLogical for whole indexes (used to snap a click to a bar). */
export function logicalToTime(times: number[], logical: number, step: number): number | null {
  const n = times.length;
  if (n === 0) return null;
  const i = Math.round(logical);
  if (i < 0) return times[0]! + i * step;
  if (i > n - 1) return times[n - 1]! + (i - (n - 1)) * step;
  return times[i]!;
}

// ------------------------------------------------------------------ shapes
export type Shape =
  | { type: "box"; t0: number; t1: number | null; p0: number; p1: number; color: string;
      fill: number; dashed?: boolean; label?: string; id?: string; selected?: boolean }
  | { type: "hline"; t0: number | null; t1: number | null; p: number; color: string;
      dashed?: boolean; width?: number; label?: string; labelRight?: boolean; id?: string;
      selected?: boolean; alpha?: number }
  | { type: "seg"; t0: number; p0: number; t1: number; p1: number; color: string;
      extend?: boolean; dashed?: boolean; width?: number; id?: string; selected?: boolean;
      alpha?: number }
  | { type: "marker"; t: number; p: number; color: string; up: boolean; label?: string;
      id?: string; selected?: boolean; alpha?: number }
  | { type: "text"; t: number; p: number; color: string; text: string; id?: string };

const iso = (s: string) => Math.floor(Date.parse(s) / 1000);
const num = (v: string | number | undefined) => (v === undefined ? NaN : Number(v));

/** Time after which only bars closed at or before `asOf` (unix s) are known; null = now. */
export function statusAt(d: Detection, asOf: number | null): DetectionStatus {
  if (asOf === null) return d.status;
  let s = d.initial_status;
  for (const e of d.history) if (iso(e.at) <= asOf) s = e.status;
  return s;
}

/** Detections known at `asOf` (no look-ahead in replay), optionally hiding invalidated ones.
 *  Window-dependent detections (S/R, Fibonacci) use later bars, so replay never shows them. */
export function visibleDetections(ds: Detection[], opts: { asOf: number | null; showInvalidated: boolean }) {
  return ds.filter((d) => {
    if (opts.asOf !== null && (d.window_dependent || iso(d.detected_at) > opts.asOf)) return false;
    return opts.showInvalidated || statusAt(d, opts.asOf) !== "invalidated";
  });
}

/** Bar-open time at which the detection reached `status` (as known at `asOf`), else null. */
function endTime(d: Detection, status: DetectionStatus, step: number, asOf: number | null) {
  const e = d.history.find((h) => h.status === status && (asOf === null || iso(h.at) <= asOf));
  return e ? iso(e.at) - step : null;
}

const SHORT: Record<string, string> = {
  break_of_structure: "BOS", change_of_character: "CHoCH", fair_value_gap: "FVG",
  order_block: "OB", liquidity_sweep: "Sweep", equal_highs: "EQH", equal_lows: "EQL",
  support_resistance: "S/R", fibonacci_retracement: "Fib", opening_range_breakout: "ORB",
  volume_spike: "Vol", swing_high: "SH", swing_low: "SL",
};
export const shortKind = (k: string) => SHORT[k] ?? k;

export function detectionShapes(d: Detection, step: number, asOf: number | null, selected = false): Shape[] {
  const st = statusAt(d, asOf);
  const color = d.direction === "bullish" ? BULL : d.direction === "bearish" ? BEAR : NEUTRAL;
  const dead = st === "invalidated";
  const faded = dead || st === "mitigated";
  const alpha = selected ? 1 : dead ? 0.4 : faded ? 0.65 : 0.9;
  const t0 = iso(d.bar_range[0]);
  const t1 = iso(d.bar_range[1]);
  const L = d.levels;
  const lbl = shortKind(d.kind) + (dead ? " ✕" : st === "mitigated" ? " ◐" : "");
  const base = { id: d.id, selected };
  switch (d.kind) {
    case "fair_value_gap":
    case "order_block":
      return [{ type: "box", ...base, t0, t1: endTime(d, "invalidated", step, asOf),
                p0: num(L.top), p1: num(L.bottom), color,
                fill: selected ? 0.3 : dead ? 0.05 : faded ? 0.09 : 0.16, dashed: dead, label: lbl }];
    case "support_resistance":
      return [{ type: "box", ...base, t0, t1: null, p0: num(L.zone_top), p1: num(L.zone_bottom),
                color, fill: selected ? 0.22 : 0.07, label: `${lbl} ×${L.touches}` }];
    case "break_of_structure":
    case "change_of_character":
      return [{ type: "hline", ...base, t0, t1, p: num(L.broken_level), color, alpha,
                dashed: dead, label: lbl, width: selected ? 2 : 1 }];
    case "equal_highs":
    case "equal_lows":
      return [{ type: "hline", ...base, t0, p: num(L.pool), color, alpha, dashed: true,
                t1: endTime(d, "mitigated", step, asOf) ?? endTime(d, "invalidated", step, asOf),
                label: lbl, width: selected ? 2 : 1 }];
    case "liquidity_sweep":
      return [
        { type: "hline", ...base, t0, t1, p: num(L.swept_level), color, alpha, dashed: true,
          width: selected ? 2 : 1 },
        { type: "marker", ...base, t: t1, p: num(L.sweep_extreme), color, alpha,
          up: d.direction === "bullish", label: lbl },
      ];
    case "fibonacci_retracement": {
      const end = endTime(d, "invalidated", step, asOf);
      const out: Shape[] = [{ type: "seg", ...base, t0, p0: num(L["1"]), t1, p1: num(L["0"]),
                              color, dashed: true, alpha }];
      for (const r of FIB_RATIOS) {
        const p = num(L[String(r)]);
        if (Number.isFinite(p)) {
          out.push({ type: "hline", ...base, t0: t1, t1: end, p, color, alpha: alpha * 0.8,
                     label: `${r}`, labelRight: true, width: selected ? 2 : 1, dashed: dead });
        }
      }
      return out;
    }
    case "opening_range_breakout":
      return [
        { type: "box", ...base, t0, t1, p0: num(L.range_high), p1: num(L.range_low), color,
          fill: selected ? 0.2 : 0.05, dashed: dead, label: lbl },
        { type: "marker", ...base, t: t1, p: num(L.breakout_close), color, alpha,
          up: d.direction === "bullish" },
      ];
    case "volume_spike":
      return [{ type: "marker", ...base, t: t1, p: num(L.low), color, alpha, up: true,
                label: `×${L.relative_volume}` }];
    case "swing_high":
    case "swing_low":
      return [{ type: "marker", ...base, t: t0, p: num(L.price), color, alpha,
                up: d.kind === "swing_low", label: lbl }];
    default:
      return [];
  }
}

/** Latest `n` detections of each kind (by detection time); n = 0 keeps everything. */
export function latestPerKind(ds: Detection[], n: number, keep: string | null = null): Detection[] {
  if (n <= 0) return ds;
  const byKind = new Map<string, Detection[]>();
  for (const d of ds) byKind.set(d.kind, [...(byKind.get(d.kind) ?? []), d]);
  const ok = new Set<string>();
  for (const list of byKind.values()) {
    list.sort((a, b) => b.detected_at.localeCompare(a.detected_at)).slice(0, n).forEach((d) => ok.add(d.id));
  }
  return ds.filter((d) => ok.has(d.id) || d.id === keep);
}

// ------------------------------------------------------------------ drawings
export const DRAWING_POINTS: Record<DrawingType, number> = {
  trendline: 2, ray: 2, hline: 1, rect: 2, fib: 2, measure: 2,
};

export function measureText(a: { t: number; p: number }, b: { t: number; p: number }, step: number) {
  const dp = b.p - a.p;
  const pct = a.p !== 0 ? (dp / a.p) * 100 : 0;
  const bars = Math.round((b.t - a.t) / step);
  const secs = Math.abs(b.t - a.t);
  const dur = secs >= 86400 ? `${(secs / 86400).toFixed(1)}d` : `${(secs / 3600).toFixed(1)}h`;
  const sign = dp >= 0 ? "+" : "";
  return `${sign}${fmtNum(dp)} (${sign}${pct.toFixed(2)}%) · ${bars} bars · ${dur}`;
}

export function fmtNum(v: number) {
  const a = Math.abs(v);
  return v.toFixed(a >= 1000 ? 2 : a >= 1 ? 4 : 6).replace(/\.?0+$/, "") || "0";
}

export function drawingShapes(dr: Drawing, step: number, selected = false): Shape[] {
  const color = dr.color ?? DRAW;
  const pts = dr.points.map((x) => ({ t: x.t, p: Number(x.p) }));
  const a = pts[0];
  const b = pts[1] ?? pts[0];
  if (!a || !b) return [];
  const base = { id: dr.id, selected, color };
  const width = selected ? 2 : 1;
  switch (dr.type) {
    case "hline":
      return [{ type: "hline", ...base, t0: null, t1: null, p: a.p, width, label: dr.text ?? fmtNum(a.p), labelRight: true }];
    case "trendline":
    case "ray":
      return [{ type: "seg", ...base, t0: a.t, p0: a.p, t1: b.t, p1: b.p, width, extend: dr.type === "ray" }];
    case "rect":
      return [{ type: "box", ...base, t0: Math.min(a.t, b.t), t1: Math.max(a.t, b.t), p0: a.p, p1: b.p,
                fill: selected ? 0.2 : 0.1, label: dr.text ?? undefined }];
    case "fib": {
      const out: Shape[] = [{ type: "seg", ...base, t0: a.t, p0: a.p, t1: b.t, p1: b.p, dashed: true, width }];
      for (const r of FIB_RATIOS) {
        const p = b.p - r * (b.p - a.p);
        out.push({ type: "hline", ...base, t0: Math.min(a.t, b.t), t1: Math.max(a.t, b.t) + 20 * step, p,
                   width, label: `${r} · ${fmtNum(p)}`, labelRight: true, alpha: 0.85 });
      }
      return out;
    }
    case "measure": {
      const c = b.p >= a.p ? BULL : BEAR;
      return [
        { type: "box", ...base, color: c, t0: Math.min(a.t, b.t), t1: Math.max(a.t, b.t), p0: a.p, p1: b.p, fill: 0.12 },
        { type: "seg", ...base, color: c, t0: a.t, p0: a.p, t1: b.t, p1: b.p, width },
        { type: "text", id: dr.id, color: c, t: b.t, p: b.p, text: measureText(a, b, step) },
      ];
    }
  }
}

/** Distance in px from point (x, y) to segment (x0, y0)-(x1, y1); extend = ray to the right. */
export function distToSegment(x: number, y: number, x0: number, y0: number, x1: number, y1: number, extend = false) {
  const dx = x1 - x0;
  const dy = y1 - y0;
  const len2 = dx * dx + dy * dy;
  let u = len2 === 0 ? 0 : ((x - x0) * dx + (y - y0) * dy) / len2;
  u = extend ? Math.max(0, u) : Math.min(1, Math.max(0, u));
  return Math.hypot(x - (x0 + u * dx), y - (y0 + u * dy));
}

/** Extend a segment to the right edge (x = width) along its slope. */
export function extendRight(x0: number, y0: number, x1: number, y1: number, width: number): [number, number] {
  if (x1 === x0) return [x1, y1];
  const dir = x1 > x0 ? 1 : -1;
  const xe = dir > 0 ? width : 0;
  return [xe, y0 + ((y1 - y0) * (xe - x0)) / (x1 - x0)];
}
