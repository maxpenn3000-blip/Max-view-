import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { AnalysisPayload, ChartPayload, Detection, PaneConfig } from "../api/types";
import { renderWithProviders } from "../test/render";
import { ChartPane } from "./ChartPane";
import { CrosshairSync } from "./sync";

// jsdom has no canvas: replace the chart library with a recorder.
const calls = vi.hoisted(() => ({
  setData: [] as unknown[][], clicks: [] as ((p: unknown) => void)[], lines: [] as unknown[], removed: false,
  added: [] as { type: unknown; pane: number | undefined; title?: string }[], primitives: [] as unknown[],
}));
vi.mock("lightweight-charts", () => {
  const series = (type: unknown, opts?: { title?: string }, pane?: number) => {
    calls.added.push({ type, pane, title: opts?.title });
    return {
      setData: (d: unknown[]) => calls.setData.push(d),
      createPriceLine: (o: unknown) => { calls.lines.push(o); return o; },
      removePriceLine: () => undefined,
      priceScale: () => ({ applyOptions: () => undefined }),
      attachPrimitive: (p: unknown) => calls.primitives.push(p),
      detachPrimitive: () => undefined,
      // 1 px = 1 price unit, y measured from 200
      coordinateToPrice: (y: number) => 200 - y,
      priceToCoordinate: (p: number) => 200 - p,
    };
  };
  return {
    CandlestickSeries: "c", HistogramSeries: "h", LineSeries: "l", LineStyle: { Dashed: 2, Dotted: 1 },
    createChart: () => ({
      // Mirrors the real library: a removed chart throws when touched.
      addSeries: series,
      removeSeries: () => { if (calls.removed) throw new Error("Value is undefined"); },
      remove: () => { calls.removed = true; },
      subscribeCrosshairMove: () => undefined, unsubscribeCrosshairMove: () => undefined,
      subscribeClick: (f: (p: unknown) => void) => calls.clicks.push(f), unsubscribeClick: () => undefined,
      setCrosshairPosition: () => undefined, clearCrosshairPosition: () => undefined,
      panes: () => [{ setHeight: () => undefined, getHeight: () => 400 }, { setHeight: () => undefined, getHeight: () => 90 }],
      removePane: () => undefined,
      // 10 px per bar
      timeScale: () => ({
        width: () => 1000, coordinateToLogical: (x: number) => x / 10, logicalToCoordinate: (l: number) => l * 10,
        setVisibleLogicalRange: () => undefined,
      }),
    }),
  };
});

const pane: PaneConfig = { symbol: "BTC/USD", timeframe: "30m", indicators: [], drawings: [] };

function serve(candles: ChartPayload | { status: number; body: unknown }) {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith("/api/candles")) {
      if ("status" in candles) return new Response(JSON.stringify(candles.body), { status: candles.status });
      return new Response(JSON.stringify(candles), { status: 200 });
    }
    if (url.startsWith("/api/analysis")) {
      analysisUrls.push(url);
      return new Response(JSON.stringify(analysis), { status: 200 });
    }
    if (url.startsWith("/api/alerts")) return new Response("[]", { status: 200 });
    if (url.startsWith("/api/quotes/last")) return new Response(JSON.stringify({ "BTC/USD": null }), { status: 200 });
    return new Response("{}", { status: 404 });
  }));
}

const bar = (t: number) => ({ t, o: "100", h: "110", l: "90", c: "105", v: "3", complete: true });
const payload: ChartPayload = {
  symbol: "BTC/USD", timeframe: "30m", kind: "candles", source: "coinbase", derived_from: "15m",
  provenance: { source: "coinbase", feed_class: "realtime", delay_seconds: 0, as_of: "2026-12-17T18:00:00Z", note: null },
  candles: [bar(1800), bar(3600), bar(5400)], points: [], gaps: [], notes: ["30m bars built from 15m bars of the same source."],
  attempts: [{ source: "kraken", error: "kraken: HTTP 503" }],
};

const fvg: Detection = {
  id: "fair_value_gap:BTC/USD:30m:1970-01-01T00:30Z:bullish", kind: "fair_value_gap", symbol: "BTC/USD",
  timeframe: "30m", direction: "bullish", formed_at: "1970-01-01T00:30:00Z", detected_at: "1970-01-01T02:00:00Z",
  bar_range: ["1970-01-01T00:30:00Z", "1970-01-01T01:30:00Z"], levels: { top: "104", bottom: "101", midpoint: "102.5" },
  status: "invalidated", initial_status: "confirmed",
  history: [{ status: "invalidated", at: "1970-01-01T02:30:00Z", price: "99", note: "closed below 101" }],
  invalidation: "A close below 101", invalidation_level: "101",
  explanation: "Low of bar 3 does not overlap the high of bar 1: gap 3.", params: { min_gap_atr: 0.1 },
  disclaimer: "Pattern detection, not a trading signal.",
};
const analysis: AnalysisPayload = {
  symbol: "BTC/USD", timeframe: "30m", kind: "analysis", engine_version: "ta-1.0.0", bars_used: 3,
  provenance: payload.provenance, indicators: { "rsi:14": { value: [{ t: 3600, v: 55 }, { t: 5400, v: 61 }] } },
  detections: [fvg], notes: [], disclaimer: "Pattern detection, not a trading signal.",
};
let analysisUrls: string[] = [];

beforeEach(() => {
  calls.setData.length = 0; calls.clicks.length = 0; calls.lines.length = 0; calls.removed = false;
  calls.added.length = 0; calls.primitives.length = 0; analysisUrls = [];
});
afterEach(() => vi.unstubAllGlobals());

describe("ChartPane", () => {
  it("draws real bars and discloses source, derivation and failover", async () => {
    serve(payload);
    renderWithProviders(<ChartPane index={0} pane={pane} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    expect(await screen.findByText("via coinbase")).toBeInTheDocument();
    expect(screen.getByText("REAL-TIME")).toBeInTheDocument();
    expect(screen.getByText("30m built from 15m bars")).toBeInTheDocument();
    expect(screen.getByText(/failover: kraken unavailable/)).toBeInTheDocument();
    await waitFor(() => expect(calls.setData.some((d) => d.length === 3)).toBe(true));
  });

  it("unmounts cleanly after drawing (regression: leaving Charts blanked the app)", async () => {
    serve(payload);
    const { unmount } = renderWithProviders(<ChartPane index={0} pane={pane} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    await screen.findByText("via coinbase");
    await waitFor(() => expect(calls.setData.length).toBeGreaterThan(0));
    expect(() => unmount()).not.toThrow();
  });

  it("shows no data, not a guess, when every source fails", async () => {
    serve({ status: 502, body: { detail: "All data sources failed", attempts: [] } });
    renderWithProviders(<ChartPane index={0} pane={pane} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    expect(await screen.findByRole("alert")).toHaveTextContent("every source for this instrument failed");
    expect(calls.setData).toHaveLength(0);
  });

  it("offers proxies when an instrument has no active source", async () => {
    serve({ symbol: "CL1!", timeframe: "1D", kind: "unavailable", reason: "No connected data source serves this instrument yet.",
            mapped_sources: ["databento"], proxies: ["USO"], candles: [], points: [] });
    const onChange = vi.fn();
    renderWithProviders(<ChartPane index={0} pane={{ ...pane, symbol: "CL1!" }} onChange={onChange} sync={new CrosshairSync()} syncEnabled />);
    fireEvent.click(await screen.findByRole("button", { name: "USO" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ symbol: "USO" }));
  });

  it("replay is labelled, starts at the clicked bar and steps forward over real bars only", async () => {
    serve(payload);
    renderWithProviders(<ChartPane index={0} pane={pane} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    fireEvent.click(await screen.findByRole("button", { name: "Replay" }));
    expect(screen.getByText("REPLAY")).toBeInTheDocument();
    expect(screen.getByText("HISTORICAL")).toBeInTheDocument();
    act(() => calls.clicks.forEach((f) => f({ time: 1800 })));
    expect(await screen.findByText(/bar 1\/3/)).toBeInTheDocument();
    expect(calls.setData.at(-2)).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Step ▸" }));
    expect(screen.getByText(/bar 2\/3/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Step ▸" }));
    expect(screen.getByRole("button", { name: "Step ▸" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Exit replay" }));
    expect(screen.queryByText("REPLAY")).not.toBeInTheDocument();
  });

  it("requests server analysis and lists detections with invalidation and a disclaimer", async () => {
    serve(payload);
    renderWithProviders(<ChartPane index={0} pane={{ ...pane, analysis: { enabled: true, modules: ["fvg"], show_invalidated: true } }}
                                   onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    fireEvent.click(await screen.findByRole("button", { name: /Analysis/ }));
    await waitFor(() => expect(analysisUrls).toHaveLength(1));
    expect(analysisUrls[0]).toContain("modules=fvg");
    expect(screen.getByRole("note")).toHaveTextContent("not a trading signal");
    fireEvent.click(await screen.findByRole("button", { name: /FVG/ }));
    expect(screen.getByText(/Invalidated if:/).parentElement).toHaveTextContent("A close below 101");
    expect(screen.getByText(/gap 3/)).toBeInTheDocument();
    expect(calls.primitives).toHaveLength(1);
  });

  it("hides invalidated detections unless asked, and a disabled analysis requests no modules", async () => {
    serve(payload);
    const { unmount } = renderWithProviders(<ChartPane index={0} pane={pane} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    fireEvent.click(await screen.findByRole("button", { name: /Analysis/ }));
    await screen.findByText(/closed bars via coinbase/);
    expect(screen.queryByRole("button", { name: /FVG/ })).not.toBeInTheDocument();
    unmount();
    analysisUrls = [];
    renderWithProviders(<ChartPane index={0} pane={{ ...pane, indicators: [{ type: "rsi" }],
      analysis: { enabled: false, modules: ["fvg"], show_invalidated: true } }} onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    await waitFor(() => expect(analysisUrls).toHaveLength(1));
    expect(analysisUrls[0]).toContain("modules=&indicators=rsi%3A14");
  });

  it("puts oscillators in their own pane and overlays on the price pane", async () => {
    serve(payload);
    renderWithProviders(<ChartPane index={0} pane={{ ...pane, indicators: [{ type: "ema", period: 50 }, { type: "rsi" }] }}
                                   onChange={() => {}} sync={new CrosshairSync()} syncEnabled />);
    await waitFor(() => expect(calls.added.some((a) => a.title === "RSI 14")).toBe(true));
    expect(calls.added.find((a) => a.title === "EMA 50")?.pane).toBe(0);
    expect(calls.added.find((a) => a.title === "RSI 14")?.pane).toBe(1);
    await waitFor(() => expect(calls.setData.some((d) => JSON.stringify(d) === JSON.stringify(
      [{ time: 3600, value: 55 }, { time: 5400, value: 61 }]))).toBe(true));
  });

  it("adds indicators from the menu", async () => {
    serve(payload);
    const onChange = vi.fn();
    renderWithProviders(<ChartPane index={0} pane={pane} onChange={onChange} sync={new CrosshairSync()} syncEnabled />);
    fireEvent.click(await screen.findByRole("button", { name: "Indicators" }));
    fireEvent.change(screen.getByLabelText("Indicator type"), { target: { value: "sma" } });
    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ indicators: [{ type: "sma", period: 200 }] }));
    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "0" } });
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
  });

  it("draws a trend line anchored to bar times and prices, then deletes it", async () => {
    serve(payload);
    const onChange = vi.fn();
    const sync = new CrosshairSync();
    function Harness() {
      const [p, setP] = useState(pane);
      return <ChartPane index={0} pane={p} onChange={(n) => { onChange(n); setP(n); }} sync={sync} syncEnabled />;
    }
    renderWithProviders(<Harness />);
    await waitFor(() => expect(calls.setData.some((d) => d.length === 3)).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Trend line" }));
    expect(screen.getByRole("status")).toHaveTextContent("click the first point");
    const hostEl = document.querySelector(".chart-host")!;  // jsdom: the host sits at (0, 0)
    fireEvent.mouseDown(hostEl, { clientX: 0, clientY: 100 });
    fireEvent.click(hostEl, { clientX: 0, clientY: 100 });                          // bar 0 @ 100
    fireEvent.mouseDown(hostEl, { clientX: 52, clientY: 80 });
    fireEvent.click(hostEl, { clientX: 52, clientY: 80 });                          // beyond last bar -> extrapolated
    // A drag (pan) is not a click and places nothing.
    fireEvent.click(screen.getByRole("button", { name: "Horizontal line" }));
    fireEvent.mouseDown(hostEl, { clientX: 10, clientY: 10 });
    fireEvent.click(hostEl, { clientX: 60, clientY: 10 });
    fireEvent.click(screen.getByRole("button", { name: "Horizontal line" }));  // tool off, selection kept
    const next = onChange.mock.calls.at(-1)![0] as PaneConfig;
    expect(next.drawings).toHaveLength(1);
    expect(next.drawings[0]).toMatchObject({ type: "trendline", points: [{ t: 1800, p: "100" }, { t: 1800 + 5 * 1800, p: "120" }] });
    fireEvent.keyDown(window, { key: "Delete" });
    expect((onChange.mock.calls.at(-1)![0] as PaneConfig).drawings).toEqual([]);
  });

  it("toggles to the Tug-of-War view on the same data and back, keeping the chart mounted", async () => {
    serve(payload);
    function Host() {
      const [p, setP] = useState<PaneConfig>(pane);
      return <ChartPane index={0} pane={p} onChange={setP} sync={new CrosshairSync()} syncEnabled />;
    }
    renderWithProviders(<Host />);
    await screen.findByText("via coinbase");
    fireEvent.click(screen.getByRole("button", { name: "Tug-of-War" }));
    expect(screen.getByTestId("tug-view")).toBeInTheDocument();
    expect(calls.removed).toBe(false); // the candlestick chart stays alive underneath for an instant switch back
    expect(screen.queryByRole("button", { name: "Replay" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Candles" }));
    expect(screen.queryByTestId("tug-view")).toBeNull();
    expect(screen.getByRole("button", { name: "Replay" })).toBeInTheDocument();
  });
});
