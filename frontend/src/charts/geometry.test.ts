import type { Detection } from "../api/types";
import {
  detectionShapes, distToSegment, drawingShapes, extendRight, FIB_RATIOS, latestPerKind, logicalToTime, measureText, statusAt,
  timeToLogical, visibleDetections,
} from "./geometry";

const times = [1000, 2000, 3000, 5000]; // a gap between 3000 and 5000
const iso = (t: number) => new Date(t * 1000).toISOString();

function det(over: Partial<Detection> = {}): Detection {
  return {
    id: "x", kind: "fair_value_gap", symbol: "BTC/USD", timeframe: "15m", direction: "bullish",
    formed_at: iso(1000), detected_at: iso(3900), bar_range: [iso(1000), iso(3000)],
    levels: { top: "10", bottom: "8" }, status: "invalidated", initial_status: "confirmed",
    history: [
      { status: "mitigated", at: iso(5900), price: "9", note: "traded into" },
      { status: "invalidated", at: iso(6900), price: "7", note: "closed below" },
    ],
    invalidation: "close below 8", invalidation_level: "8", explanation: "", params: {}, disclaimer: "",
    ...over,
  };
}

describe("time mapping", () => {
  it("maps bar times to indexes, interpolates inside gaps and extrapolates beyond the data", () => {
    expect(timeToLogical(times, 2000, 1000)).toBe(1);
    expect(timeToLogical(times, 4000, 1000)).toBe(2.5);
    expect(timeToLogical(times, 7000, 1000)).toBe(5);
    expect(timeToLogical(times, 0, 1000)).toBe(-1);
    expect(timeToLogical([], 0, 1000)).toBeNull();
  });
  it("snaps logical positions back to bar times, extending by the timeframe step", () => {
    expect(logicalToTime(times, 1.4, 1000)).toBe(2000);
    expect(logicalToTime(times, 5, 1000)).toBe(7000);
    expect(logicalToTime(times, -2, 1000)).toBe(-1000);
  });
});

describe("detections over time (no look-ahead)", () => {
  it("reports the status that was known at a past time", () => {
    const d = det();
    expect(statusAt(d, null)).toBe("invalidated");
    expect(statusAt(d, 4000)).toBe("confirmed");
    expect(statusAt(d, 5900)).toBe("mitigated");
    expect(statusAt(d, 7000)).toBe("invalidated");
  });
  it("hides detections not yet completed at the replay time, and invalidated ones unless asked", () => {
    const d = det();
    expect(visibleDetections([d], { asOf: 3000, showInvalidated: true })).toHaveLength(0);
    expect(visibleDetections([d], { asOf: 4000, showInvalidated: false })).toHaveLength(1);
    expect(visibleDetections([d], { asOf: null, showInvalidated: false })).toHaveLength(0);
    expect(visibleDetections([d], { asOf: null, showInvalidated: true })).toHaveLength(1);
  });
  it("never shows window-dependent detections (S/R, Fibonacci) in replay", () => {
    const sr = det({ kind: "support_resistance", window_dependent: true, history: [], status: "confirmed" });
    expect(visibleDetections([sr], { asOf: 1e12, showInvalidated: true })).toHaveLength(0);
    expect(visibleDetections([sr], { asOf: null, showInvalidated: false })).toHaveLength(1);
  });
  it("draws an FVG box that ends at its invalidation bar, or runs on while still valid", () => {
    const [box] = detectionShapes(det(), 1000, null);
    expect(box).toMatchObject({ type: "box", t0: 1000, t1: 5900, p0: 10, p1: 8, dashed: true });
    const [early] = detectionShapes(det(), 1000, 4000);
    expect(early).toMatchObject({ type: "box", t1: null, dashed: false });
  });
  it("draws structure breaks from the broken swing to the breaking bar", () => {
    const s = detectionShapes(det({ kind: "break_of_structure", status: "confirmed", history: [],
                                    levels: { broken_level: "12", break_close: "13" } }), 1000, null);
    expect(s).toEqual([expect.objectContaining({ type: "hline", t0: 1000, t1: 3000, p: 12, label: "BOS" })]);
  });
});

describe("latestPerKind", () => {
  it("keeps the newest N of each kind plus the selected one", () => {
    const mk = (id: string, kind: string, t: number) => det({ id, kind, detected_at: iso(t) });
    const ds = [mk("a1", "a", 1), mk("a2", "a", 2), mk("a3", "a", 3), mk("b1", "b", 1)];
    expect(latestPerKind(ds, 1).map((d) => d.id)).toEqual(["a3", "b1"]);
    expect(latestPerKind(ds, 1, "a1").map((d) => d.id)).toEqual(["a1", "a3", "b1"]);
    expect(latestPerKind(ds, 0)).toHaveLength(4);
  });
});

describe("drawings", () => {
  it("builds every Fibonacci level between the two anchors", () => {
    const s = drawingShapes({ id: "f", type: "fib", points: [{ t: 1000, p: "100" }, { t: 2000, p: "200" }] }, 1000);
    const levels = s.filter((x) => x.type === "hline").map((x) => (x.type === "hline" ? x.p : 0));
    expect(levels).toEqual(FIB_RATIOS.map((r) => 200 - r * 100));
  });
  it("summarises a measurement", () => {
    expect(measureText({ t: 0, p: 100 }, { t: 7200, p: 110 }, 900)).toBe("+10 (+10.00%) · 8 bars · 2.0h");
  });
  it("hit-tests segments and rays", () => {
    expect(distToSegment(5, 1, 0, 0, 10, 0)).toBe(1);
    expect(distToSegment(20, 0, 0, 0, 10, 0)).toBe(10);
    expect(distToSegment(20, 0, 0, 0, 10, 0, true)).toBe(0);
    expect(extendRight(0, 0, 10, 10, 100)).toEqual([100, 100]);
  });
});
