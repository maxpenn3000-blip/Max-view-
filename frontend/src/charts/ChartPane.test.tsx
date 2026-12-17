import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import type { ChartPayload, PaneConfig } from "../api/types";
import { renderWithProviders } from "../test/render";
import { ChartPane } from "./ChartPane";
import { CrosshairSync } from "./sync";

// jsdom has no canvas: replace the chart library with a recorder.
const calls = vi.hoisted(() => ({ setData: [] as unknown[][], clicks: [] as ((p: unknown) => void)[], lines: [] as unknown[], removed: false }));
vi.mock("lightweight-charts", () => {
  const series = () => ({
    setData: (d: unknown[]) => calls.setData.push(d),
    createPriceLine: (o: unknown) => { calls.lines.push(o); return o; },
    removePriceLine: () => undefined,
    priceScale: () => ({ applyOptions: () => undefined }),
  });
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

beforeEach(() => { calls.setData.length = 0; calls.clicks.length = 0; calls.lines.length = 0; calls.removed = false; });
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
});
