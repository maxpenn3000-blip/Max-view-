import type { SnapshotRow } from "../api/types";
import { applyFilters, EMPTY, PRESETS, sortRows } from "./filter";

const row = (symbol: string, m: Record<string, unknown> | null, recent: SnapshotRow["recent"] = [],
  asset_class: SnapshotRow["asset_class"] = "crypto"): SnapshotRow => ({
  symbol, name: symbol, asset_class, sector: null, proxies: [],
  status: m ? "ok" : "no_source", reason: m ? undefined : "No free data source is mapped.",
  metrics: m ? ({ bars: 200, ...m } as SnapshotRow["metrics"]) : undefined, recent,
});
const bos = (tf: "15m" | "4h", direction: "bullish" | "bearish") =>
  ({ id: `${tf}${direction}`, timeframe: tf, kind: "break_of_structure", direction, status: "confirmed" as const,
     detected_at: "2026-12-18T10:00:00+00:00" });

const rows = [
  row("BTC/USD", { chg_1d: 2.5, rsi14: 72, new_high_20d: true }, [bos("15m", "bullish")]),
  row("ETH/USD", { chg_1d: -1.0, rsi14: 28 }, [bos("4h", "bearish")]),
  row("SOL/USD", { chg_1d: null, rsi14: null }),
  row("ES1!", null, [], "future"),
];

describe("screener filters", () => {
  it("presets select by detection direction, RSI and 20D extremes", () => {
    const by = (id: string) => applyFilters(rows, PRESETS.find((p) => p.id === id)!.filters).map((r) => r.symbol);
    expect(by("bull_struct")).toEqual(["BTC/USD"]);
    expect(by("bear_struct")).toEqual(["ETH/USD"]);
    expect(by("rsi_hi")).toEqual(["BTC/USD"]);
    expect(by("rsi_lo")).toEqual(["ETH/USD"]);
    expect(by("hi20")).toEqual(["BTC/USD"]);
  });
  it("never lets a missing value pass a range filter", () => {
    const out = applyFilters(rows, { ...EMPTY, ranges: { chg_1d: { min: -100 } } }).map((r) => r.symbol);
    expect(out).toEqual(["BTC/USD", "ETH/USD"]);
  });
  it("filters by class, text, data presence and detection timeframe", () => {
    expect(applyFilters(rows, { ...EMPTY, classes: ["future"] }).map((r) => r.symbol)).toEqual(["ES1!"]);
    expect(applyFilters(rows, { ...EMPTY, q: "eth" })).toHaveLength(1);
    expect(applyFilters(rows, { ...EMPTY, withDataOnly: true })).toHaveLength(3);
    const det = { kinds: [], direction: "any" as const, timeframes: ["4h" as const] };
    expect(applyFilters(rows, { ...EMPTY, det }).map((r) => r.symbol)).toEqual(["ETH/USD"]);
  });
  it("sorts numbers both ways with missing values last", () => {
    expect(sortRows(rows, "chg_1d", true).map((r) => r.symbol)).toEqual(["BTC/USD", "ETH/USD", "ES1!", "SOL/USD"]);
    expect(sortRows(rows, "chg_1d", false).map((r) => r.symbol)).toEqual(["ETH/USD", "BTC/USD", "ES1!", "SOL/USD"]);
    expect(sortRows(rows, "symbol", false)[0]!.symbol).toBe("BTC/USD");
  });
});
