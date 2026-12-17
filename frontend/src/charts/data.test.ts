import { describe, expect, it } from "vitest";
import { applyGrid, barAt, DEFAULT_LAYOUT, fmtPrice, refetchMs, toBars } from "./data";

const c = (t: number, o: string, cl: string, v: string | null = "1") =>
  ({ t, o, h: "10", l: "0", c: cl, v, complete: true });

describe("chart data", () => {
  it("converts bars and colours volume by direction", () => {
    const { bars, volume } = toBars([c(1, "1", "2"), c(2, "2", "1")]);
    expect(bars[0]).toEqual({ time: 1, open: 1, high: 10, low: 0, close: 2 });
    expect(volume?.map((v) => v.color)).toEqual(["#3fb68b66", "#ef5a6f66"]);
  });

  it("hides volume entirely when any bar lacks it (never fills in)", () => {
    expect(toBars([c(1, "1", "2"), c(2, "1", "2", null)]).volume).toBeNull();
    expect(toBars([]).volume).toBeNull();
  });

  it("finds the bar under a time for crosshair sync", () => {
    const bars = [{ time: 10 }, { time: 20 }, { time: 30 }];
    expect(barAt(bars, 5)).toBe(-1);
    expect(barAt(bars, 20)).toBe(1);
    expect(barAt(bars, 29)).toBe(1);
    expect(barAt(bars, 99)).toBe(2);
  });

  it("resizes grids keeping existing panes", () => {
    const four = applyGrid(DEFAULT_LAYOUT, "2x2");
    expect(four.panes).toHaveLength(4);
    expect(four.panes[3]?.symbol).toBe("BTC/USD");
    const one = applyGrid({ ...four, panes: four.panes.map((p, i) => ({ ...p, symbol: `S${i}` })) }, "1x1");
    expect(one.panes.map((p) => p.symbol)).toEqual(["S0"]);
  });

  it("refetches intraday faster than daily", () => {
    expect(refetchMs("15m")).toBeLessThan(refetchMs("1D"));
  });

  it("formats prices without inventing precision", () => {
    expect(fmtPrice(null)).toBe("—");
    expect(fmtPrice("46247.98")).toBe("46,247.98");
    expect(fmtPrice("1.08423")).toBe("1.08423");
  });
});
