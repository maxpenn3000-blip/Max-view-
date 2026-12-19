import { fireEvent, screen, within } from "@testing-library/react";
import { Route, Routes, useLocation } from "react-router-dom";
import type { ConfirmationPayload, Detection, SnapshotsPayload } from "../api/types";
import { ConfirmationView } from "../charts/ConfirmationView";
import { mockFetch } from "../test/fixtures";
import { renderWithProviders } from "../test/render";
import { Heatmaps } from "./Heatmaps";
import { Screener } from "./Screener";

const prov = { source: "coinbase", feed_class: "realtime" as const, delay_seconds: 0, as_of: "2026-12-18T00:00:00Z", note: null };
const snapshots: SnapshotsPayload = {
  meta: { finished_at: new Date().toISOString(), duration_s: 3.2, scanned: 2, ok: 2, errors: 0 },
  rows: [
    { symbol: "BTC/USD", name: "Bitcoin", asset_class: "crypto", sector: null, proxies: [], status: "ok", kind: "candles",
      provenance: prov, computed_at: new Date().toISOString(),
      metrics: { bars: 259, last: 97000, last_time: "2026-12-18T00:00:00+00:00", last_bar_complete: false,
        chg_1d: 2.34, chg_1w: 5, chg_1m: -3, rsi14: 61.2, dist_sma200: 8, atr_pct: 3.1, rvol: 1.4, dollar_volume: 2e9 },
      recent: [{ id: "d1", timeframe: "15m", kind: "break_of_structure", direction: "bullish", status: "confirmed",
        detected_at: "2026-12-18T10:00:00+00:00" }] },
    { symbol: "ETH/USD", name: "Ether", asset_class: "crypto", sector: null, proxies: [], status: "ok", kind: "candles",
      provenance: prov, metrics: { bars: 259, last: 3500, chg_1d: -1.5, rsi14: 44 }, recent: [] },
    { symbol: "ES1!", name: "E-mini S&P", asset_class: "future", sector: null, proxies: ["SPY"], status: "no_source",
      reason: "No free data source is mapped." },
  ],
};

function Where() { return <p data-testid="where">{useLocation().pathname + useLocation().search}</p>; }

beforeEach(() => vi.stubGlobal("fetch", mockFetch({ "/api/snapshots": snapshots })));
afterEach(() => vi.unstubAllGlobals());

describe("Heatmaps", () => {
  it("draws one tile per instrument with values, reasons and click-to-chart", async () => {
    renderWithProviders(<Routes><Route path="/heatmaps" element={<Heatmaps />} /><Route path="/charts" element={<Where />} /></Routes>, "/heatmaps");
    const map = await screen.findByRole("list", { name: "Market heatmap" });
    const btc = await within(map).findByText("BTC/USD");
    expect(within(map).getAllByRole("listitem")).toHaveLength(3);
    expect(within(map).getByText("+2.34%")).toBeInTheDocument();
    const es = map.querySelector('[data-symbol="ES1!"]')!;
    expect(es).toHaveAttribute("title", expect.stringContaining("No free data source is mapped."));
    expect(es.className).toContain("nodata");
    expect(screen.getByTestId("scan-meta")).toHaveTextContent("2 of 3 instruments have a value for 1D change");
    fireEvent.click(btc.closest("button")!);
    expect(screen.getByTestId("where")).toHaveTextContent("/charts?symbol=BTC%2FUSD");
  });

  it("switches colour metric and labels instruments without that value", async () => {
    renderWithProviders(<Routes><Route path="/heatmaps" element={<Heatmaps />} /></Routes>, "/heatmaps?color=atr_pct");
    const map = await screen.findByRole("list", { name: "Market heatmap" });
    await within(map).findByText("3.10%");
    expect(map.querySelector('[data-symbol="ETH/USD"]')!.className).toContain("nodata");
    expect(screen.getByLabelText("Colour metric")).toHaveValue("atr_pct");
  });
});

describe("Screener", () => {
  it("lists all instruments, applies presets and shows reasons for missing data", async () => {
    renderWithProviders(<Screener />);
    expect(await screen.findByText("3 of 3 instruments", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("No free data source is mapped.")).toBeInTheDocument();
    expect(screen.getByText(/BOS 15m/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Bullish BOS/CHoCH" }));
    expect(screen.getByTestId("screener-count")).toHaveTextContent("1 of 3 instruments");
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    fireEvent.click(screen.getByRole("button", { name: /1D %/ }));
    const syms = [...document.querySelectorAll("tbody tr")].map((r) => r.getAttribute("data-symbol"));
    expect(syms).toEqual(["BTC/USD", "ETH/USD", "ES1!"]);
  });
});

describe("ConfirmationView", () => {
  const det = { id: "bos:BTC", kind: "break_of_structure", symbol: "BTC/USD", timeframe: "15m", direction: "bullish",
    detected_at: "2026-12-18T10:00:00+00:00" } as unknown as Detection;
  const conf: ConfirmationPayload = {
    symbol: "BTC/USD", timeframe: "15m", direction: "bullish", as_of: "2026-12-18T10:00:00+00:00",
    state: "agree", summary: "2 of 2 independent markets agree.", limitations: ["ETH/USD data is realtime but SOL is delayed."],
    params: {}, graph_version: "rel-1.0.0", engine_version: "confirm-1.0.0", disclaimer: "Not a trading signal.",
    run_id: 7, created_at: "2026-12-18T10:01:00Z", detection_id: "bos:BTC",
    evidence: [{ symbol: "ETH/USD", group: "ETH/USD", expected_sign: 1, mechanism: "crypto beta", state: "agree",
      note: "Rose 1.2 SD with the relationship holding.", feed_class: "realtime", source: "coinbase",
      stats: { n: 118, window_start: null, window_end: null, correlation: 0.81, beta: 1.1, lead_lag: 0, lead_lag_corr: 0.81,
        chunk_correlations: [0.8, 0.79, 0.84], stable: true }, move_return: 0.01, move_z: 1.2, limitations: [], counted: true }],
  };
  it("fetches on demand and shows state, statistics with n, and limitations", async () => {
    const fetchMock = mockFetch({ "/api/confirmation": conf });
    vi.stubGlobal("fetch", fetchMock);
    renderWithProviders(<ConfirmationView det={det} />);
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Check related markets" }));
    expect(await screen.findByText("Related markets agree")).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[0]![0])).toContain("detection_id=bos%3ABTC");
    expect(screen.getByText(/n=118 · r=0.81 · β=1.10/)).toBeInTheDocument();
    expect(screen.getByText(/SOL is delayed/)).toBeInTheDocument();
    expect(screen.getByText(/Not a trading signal/)).toBeInTheDocument();
  });
  it("refuses neutral detections instead of inventing a direction", () => {
    renderWithProviders(<ConfirmationView det={{ ...det, direction: "neutral" }} />);
    expect(screen.getByText(/needs a bullish or bearish detection/)).toBeInTheDocument();
  });
});
