/** Tug-of-War view: pure model. Everything here is derived from real candles and live quotes;
 *  when the inputs cannot support a value, the value is null and the UI says why. */
import type { ApiCandle } from "../api/types";

export interface Tick { t: number; price: number; side?: "buy" | "sell"; size?: number }

export interface Round {
  start: number; end: number; // unix seconds; the bar closes at `end`
  open: number; high: number; low: number; last: number;
  openSource: "bar" | "first_tick"; // where the open came from
  volume: number | null; // current bar volume from the candles API (null if not reported)
}

/** The round (bar) in progress at `now`, or null when no current bar can be established. */
export function currentRound(candles: ApiCandle[], step: number, now: number,
  livePrice: number | null, firstTick: Tick | null): Round | null {
  const last = candles.at(-1);
  if (!last) return null;
  const fold = (r: Round): Round => (livePrice === null ? r : {
    ...r, last: livePrice, high: Math.max(r.high, livePrice), low: Math.min(r.low, livePrice),
  });
  if (!last.complete && now < last.t + step) {
    return fold({ start: last.t, end: last.t + step, open: +last.o, high: +last.h, low: +last.l,
      last: +last.c, openSource: "bar", volume: last.v === null ? null : +last.v });
  }
  // The new bar has started but the candles API has not returned it yet: open it from the first
  // live tick seen inside it (labelled), never from the previous close.
  const start = last.t + step;
  if (now >= start && now < start + step && firstTick && firstTick.t >= start) {
    const o = firstTick.price;
    return fold({ start, end: start + step, open: o, high: o, low: o, last: o, openSource: "first_tick", volume: null });
  }
  return null;
}

export interface Pressure {
  buyers: number | null; // 0..100, null = not enough information
  label: "Order Flow" | "Price Pressure Proxy";
  method: string;
}

const MIN_TICKS = 5;
/** Order Flow when ticks carry aggressor side and size; otherwise a proxy from tick direction
 *  (magnitude-weighted up vs down moves), falling back to bar geometry (close location in range). */
export function pressure(ticks: Tick[], r: Round | null): Pressure {
  const flow = ticks.filter((t) => t.side && t.size !== undefined && t.size > 0);
  if (flow.length >= MIN_TICKS && flow.length === ticks.length) {
    const buy = flow.filter((t) => t.side === "buy").reduce((a, t) => a + t.size!, 0);
    const sell = flow.filter((t) => t.side === "sell").reduce((a, t) => a + t.size!, 0);
    return { buyers: (buy / (buy + sell)) * 100, label: "Order Flow", method: `aggressor volume, ${flow.length} trades` };
  }
  let up = 0, down = 0, moves = 0;
  for (let i = 1; i < ticks.length; i++) {
    const d = ticks[i]!.price - ticks[i - 1]!.price;
    if (d > 0) { up += d; moves++; } else if (d < 0) { down -= d; moves++; }
  }
  if (moves >= MIN_TICKS && up + down > 0) {
    return { buyers: (up / (up + down)) * 100, label: "Price Pressure Proxy", method: `tick direction, ${moves} price changes` };
  }
  if (r && r.high > r.low) {
    return { buyers: ((r.last - r.low) / (r.high - r.low)) * 100, label: "Price Pressure Proxy",
      method: "bar geometry: close location in the bar's range" };
  }
  return { buyers: null, label: "Price Pressure Proxy", method: "not enough price movement yet" };
}

/** Current bar volume / average of the previous 20 complete bars. Null when any is missing. */
export function volumeRatio(candles: ApiCandle[], current: Round | null): number | null {
  if (!current || current.volume === null) return null;
  const prior = candles.filter((c) => c.complete && c.t < current.start).slice(-20);
  if (prior.length < 20 || prior.some((c) => c.v === null)) return null;
  const avg = prior.reduce((a, c) => a + Number(c.v), 0) / 20;
  return avg > 0 ? current.volume / avg : null;
}

/** MM:SS, or H:MM:SS for an hour or more. */
export function countdown(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  const p = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${p(m)}:${p(ss)}` : `${p(m)}:${p(ss)}`;
}

/** One semi-implicit Euler step of a damped spring (stable for dt <= 50 ms). */
export function springStep(pos: number, vel: number, target: number, dt: number,
  stiffness = 140, damping = 14): { pos: number; vel: number } {
  const h = Math.min(dt, 0.05);
  const v = vel + (stiffness * (target - pos) - damping * vel) * h;
  return { pos: pos + v * h, vel: v };
}

export interface Levels { entry?: number | null; stop?: number | null; target?: number | null }
/** A warning when the stop or target is on the wrong side of the entry (direction from the target). */
export function levelWarning(l: Levels): string | null {
  const { entry, stop, target } = l;
  if (entry == null || stop == null || target == null) return null;
  const long = target > entry;
  if (long ? stop >= entry : stop <= entry) return `Stop is on the wrong side of the entry for a ${long ? "long" : "short"}.`;
  return null;
}

export interface RoundSummary {
  start: number; open: number; high: number; low: number; close: number; changePct: number;
  buyers: number | null; pressureLabel: string; volumeRatio: number | null; openSource: Round["openSource"];
}
export function summarize(r: Round, p: Pressure, vr: number | null): RoundSummary {
  return { start: r.start, open: r.open, high: r.high, low: r.low, close: r.last,
    changePct: r.open ? ((r.last - r.open) / r.open) * 100 : 0, buyers: p.buyers,
    pressureLabel: p.label, volumeRatio: vr, openSource: r.openSource };
}

/** Seconds into the round at which the current high and low were first observed live.
 *  Null when the extreme was set before the view saw it (it then came from the candles API). */
export function extremeTimes(ticks: Tick[], r: Round | null): { high: number | null; low: number | null } {
  if (!r) return { high: null, low: null };
  const inRound = ticks.filter((t) => t.t >= r.start && t.t < r.end);
  const hit = (p: number) => inRound.find((t) => t.price === p);
  const h = hit(r.high), l = hit(r.low);
  return { high: h ? h.t - r.start : null, low: l ? l.t - r.start : null };
}

/** Round, readable tick values for a price ruler covering [lo, hi]. */
export function rulerTicks(lo: number, hi: number, target = 6): number[] {
  if (!(hi > lo)) return [];
  const raw = (hi - lo) / target, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-12; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

/** Spread label centres (each with a height) so none overlap, keeping order and staying inside
 *  [lo, hi] where possible. Returns the adjusted centres in the input order. */
export function spreadLabels(items: { y: number; h: number }[], lo: number, hi: number): number[] {
  const order = items.map((it, i) => ({ ...it, i })).sort((a, b) => a.y - b.y);
  const ys = order.map((o) => o.y);
  for (let k = 1; k < order.length; k++) {
    const min = ys[k - 1]! + (order[k - 1]!.h + order[k]!.h) / 2;
    if (ys[k]! < min) ys[k] = min;
  }
  const last = order.length - 1;
  if (last >= 0 && ys[last]! + order[last]!.h / 2 > hi) { // push back up from the bottom edge
    ys[last] = hi - order[last]!.h / 2;
    for (let k = last - 1; k >= 0; k--) {
      const max = ys[k + 1]! - (order[k]!.h + order[k + 1]!.h) / 2;
      if (ys[k]! > max) ys[k] = max;
    }
  }
  if (ys.length && ys[0]! - order[0]!.h / 2 < lo) ys[0] = Math.max(ys[0]!, lo + order[0]!.h / 2);
  const out = new Array<number>(items.length);
  order.forEach((o, k) => { out[o.i] = ys[k]!; });
  return out;
}
