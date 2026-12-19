import type { SnapshotRow } from "../api/types";
import { colorFor, metricDef, NO_DATA, weights } from "./metrics";
import { squarify } from "./treemap";

describe("squarify", () => {
  const box = { x: 0, y: 0, w: 600, h: 400 };
  it("areas are proportional to weights and tiles stay inside the box without overlap", () => {
    const items = [6, 6, 4, 3, 2, 2, 1];
    const out = squarify(items, (v) => v, box);
    expect(out).toHaveLength(items.length);
    const total = items.reduce((a, b) => a + b, 0);
    for (const t of out) {
      expect(t.w * t.h).toBeCloseTo((t.item / total) * 600 * 400, 3);
      expect(t.x).toBeGreaterThanOrEqual(-1e-9); expect(t.y).toBeGreaterThanOrEqual(-1e-9);
      expect(t.x + t.w).toBeLessThanOrEqual(600 + 1e-6); expect(t.y + t.h).toBeLessThanOrEqual(400 + 1e-6);
    }
    for (let i = 0; i < out.length; i++) for (let j = i + 1; j < out.length; j++) {
      const a = out[i]!, b = out[j]!;
      const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
      const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      expect(ox <= 1e-6 || oy <= 1e-6).toBe(true);
    }
  });
  it("keeps equal tiles near square and drops non-positive weights", () => {
    const out = squarify([1, 1, 1, 1, 0, -2, NaN], (v) => v, { x: 0, y: 0, w: 400, h: 400 });
    expect(out).toHaveLength(4);
    for (const t of out) expect(Math.max(t.w / t.h, t.h / t.w)).toBeLessThan(1.01);
    expect(squarify([], (v: number) => v, box)).toEqual([]);
  });
});

describe("heatmap colours", () => {
  it("diverging scale is grey at the centre, saturates, and marks missing values", () => {
    const d = metricDef("chg_1d");
    expect(colorFor(0, d)).toBe("#383838");
    expect(colorFor(50, d)).toBe("#519ced");
    expect(colorFor(-50, d)).toBe("#eb6263");
    expect(colorFor(null, d)).toBe(NO_DATA);
    expect(colorFor(Number.NaN, d)).toBe(NO_DATA);
    expect(colorFor(50, metricDef("rsi14"))).toBe("#383838");
  });
  it("sizes rows without volume at the median and flags them", () => {
    const row = (symbol: string, dv: number | null) =>
      ({ symbol, status: "ok", metrics: { bars: 1, dollar_volume: dv } }) as unknown as SnapshotRow;
    const w = weights([row("A", 100), row("B", 400), row("C", 900), row("D", null)], "dollar_volume");
    expect(w.get("A")).toEqual({ w: 10, estimated: false });
    expect(w.get("D")).toEqual({ w: 20, estimated: true });
    expect(weights([row("A", 5)], "equal").get("A")).toEqual({ w: 1, estimated: false });
  });
});
