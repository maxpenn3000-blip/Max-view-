import type { ApiCandle } from "../api/types";
import {
  countdown, currentRound, extremeTimes, levelWarning, pressure, rulerTicks, spreadLabels, springStep, summarize,
  volumeRatio,
} from "./model";

const STEP = 900;
const bar = (i: number, o: number, h: number, l: number, c: number, v: number | null = 100, complete = true): ApiCandle =>
  ({ t: 1_800_000_000 + i * STEP, o: String(o), h: String(h), l: String(l), c: String(c), v: v === null ? null : String(v), complete });
const hist = Array.from({ length: 21 }, (_, i) => bar(i, 100, 101, 99, 100.5));
const T = (i: number) => 1_800_000_000 + i * STEP;

describe("currentRound", () => {
  it("folds the live price into the forming bar", () => {
    const candles = [...hist, bar(21, 100, 102, 99.5, 101, 250, false)];
    const r = currentRound(candles, STEP, T(21) + 60, 103, null)!;
    expect(r).toMatchObject({ start: T(21), end: T(22), open: 100, high: 103, low: 99.5, last: 103, openSource: "bar", volume: 250 });
    expect(currentRound(candles, STEP, T(21) + 60, 99, null)!.low).toBe(99);
  });
  it("opens a not-yet-returned bar from the first tick inside it, never from the prior close", () => {
    const r = currentRound(hist, STEP, T(21) + 5, 100.7, { t: T(21) + 2, price: 100.6 })!;
    expect(r).toMatchObject({ start: T(21), open: 100.6, high: 100.7, low: 100.6, openSource: "first_tick", volume: null });
    expect(currentRound(hist, STEP, T(21) + 5, 100.7, { t: T(21) - 1, price: 100.6 })).toBeNull();
    expect(currentRound(hist, STEP, T(23), null, null)).toBeNull(); // stale data: no bar in progress
    expect(currentRound([], STEP, T(0), 1, null)).toBeNull();
  });
});

describe("pressure", () => {
  const r = { start: 0, end: 900, open: 100, high: 110, low: 100, last: 107.5, openSource: "bar" as const, volume: null };
  it("uses Order Flow only when every tick has aggressor side and size", () => {
    const flow = [1, 2, 3, 4, 5].map((i) => ({ t: i, price: 100, side: (i <= 4 ? "buy" : "sell") as "buy" | "sell", size: 1 }));
    expect(pressure(flow, r)).toMatchObject({ buyers: 80, label: "Order Flow" });
    expect(pressure([...flow, { t: 6, price: 101 }], r).label).toBe("Price Pressure Proxy");
  });
  it("weights tick direction by size of move, then falls back to bar geometry, then to nothing", () => {
    const prices = [100, 101, 100.5, 101.5, 102.5, 102];
    const p = pressure(prices.map((price, t) => ({ t, price })), r);
    expect(p.label).toBe("Price Pressure Proxy");
    expect(p.buyers).toBeCloseTo((3 / 4) * 100);
    expect(p.method).toContain("tick direction");
    expect(pressure([], r)).toMatchObject({ buyers: 75, method: expect.stringContaining("bar geometry") });
    expect(pressure([], { ...r, high: 100, low: 100 }).buyers).toBeNull();
  });
});

describe("helpers", () => {
  it("volume ratio needs 20 complete bars with volume", () => {
    const r = currentRound([...hist, bar(21, 100, 101, 99, 100, 250, false)], STEP, T(21) + 1, null, null);
    expect(volumeRatio(hist, r)).toBeCloseTo(2.5);
    expect(volumeRatio(hist.slice(5), r)).toBeNull();
    expect(volumeRatio([...hist.slice(0, 20), bar(20, 1, 1, 1, 1, null)], r)).toBeNull();
  });
  it("formats the countdown and never goes negative", () => {
    expect(countdown(65)).toBe("01:05");
    expect(countdown(0.2)).toBe("00:01");
    expect(countdown(-3)).toBe("00:00");
    expect(countdown(4 * 3600 - 1)).toBe("3:59:59");
  });
  it("spring settles on its target", () => {
    let s = { pos: 0, vel: 0 };
    for (let i = 0; i < 300; i++) s = springStep(s.pos, s.vel, 100, 1 / 60);
    expect(s.pos).toBeCloseTo(100, 1);
    expect(springStep(0, 0, 100, 5).pos).toBeLessThan(100); // huge dt is clamped, no blow-up
  });
  it("flags a stop on the wrong side", () => {
    expect(levelWarning({ entry: 100, stop: 95, target: 110 })).toBeNull();
    expect(levelWarning({ entry: 100, stop: 105, target: 110 })).toMatch(/long/);
    expect(levelWarning({ entry: 100, stop: 95, target: 90 })).toMatch(/short/);
  });
  it("knows when the extremes were observed and makes round ruler ticks", () => {
    const r = { start: 0, end: 900, open: 100, high: 102, low: 99, last: 101, openSource: "bar" as const, volume: null };
    expect(extremeTimes([{ t: 12, price: 102 }, { t: 30, price: 101 }], r)).toEqual({ high: 12, low: null });
    expect(rulerTicks(99.3, 102.6)).toEqual([100, 101, 102]);
    expect(rulerTicks(99.3, 100.4)).toEqual([99.4, 99.6, 99.8, 100, 100.2, 100.4]);
    expect(rulerTicks(1, 1)).toEqual([]);
    expect(summarize(r, { buyers: 60, label: "Price Pressure Proxy", method: "" }, 1.5))
      .toMatchObject({ close: 101, changePct: 1, buyers: 60, volumeRatio: 1.5 });
  });
});

describe("spreadLabels", () => {
  it("separates overlapping labels, keeps order and respects the bottom edge", () => {
    expect(spreadLabels([{ y: 100, h: 30 }, { y: 105, h: 20 }, { y: 300, h: 30 }], 0, 400)).toEqual([100, 125, 300]);
    const ys = spreadLabels([{ y: 390, h: 30 }, { y: 392, h: 20 }], 0, 400);
    expect(ys[1]).toBe(390);
    expect(ys[1]! - ys[0]!).toBe(25);
  });
});
