import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { ChartPayload } from "../api/types";
import type { QuoteEvent } from "../realtime/bus";
import { TugOfWar } from "./TugOfWar";

const STEP = 900;
const T0 = 1_800_000_000; // a bar boundary (divisible by 900)
const bar = (i: number, v: string | null = "100", complete = true, o = "100", h = "101", l = "99", c = "100.5") =>
  ({ t: T0 + i * STEP, o, h, l, c, v, complete });
const data: ChartPayload = {
  symbol: "BTC/USD", timeframe: "15m", kind: "candles", source: "coinbase", candles: [
    ...Array.from({ length: 20 }, (_, i) => bar(i - 20)),
    bar(0, "300", false, "100", "102", "99.5", "101"),
  ], points: [],
  provenance: { source: "coinbase", feed_class: "realtime", delay_seconds: 0, as_of: "", note: null },
};
const quote = (last: string, secs: number): QuoteEvent => ({
  type: "quote", symbol: "BTC/USD", bid: null, ask: null, last, source: "coinbase", feed_class: "realtime",
  delay_seconds: 0, as_of: new Date((T0 + secs) * 1000).toISOString(), note: null,
});

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime((T0 + 600) * 1000); });
afterEach(() => vi.useRealTimers());

describe("TugOfWar", () => {
  it("shows the forming bar, an honest pressure label, volume activity and the countdown", () => {
    render(<TugOfWar symbol="BTC/USD" step={STEP} data={data} quote={quote("101.2", 590)} levels={{}} onLevels={() => {}} />);
    expect(screen.getByTestId("round-countdown")).toHaveTextContent("05:00");
    expect(screen.getByTestId("pressure-label")).toHaveTextContent("Price Pressure Proxy");
    expect(screen.getByTestId("pressure-label")).toHaveTextContent("bar geometry");
    expect(screen.getByTestId("activity")).toHaveTextContent("3.00× 20-bar avg volume");
    expect(screen.getByTestId("open-anchor")).toHaveTextContent("Open 100");
    expect(screen.getByTestId("high-ghost")).toHaveTextContent("High 102");
    expect(screen.getByTestId("high-ghost")).toHaveTextContent("set before this view opened");
    expect(screen.getByTestId("low-ghost")).toHaveTextContent("Low 99.5");
    expect(screen.getByText(/not from actual buy\/sell orders/)).toBeInTheDocument();
  });

  it("switches to tick direction once prices move, and stamps a round card at 00:00", () => {
    const { rerender } = render(<TugOfWar symbol="BTC/USD" step={STEP} data={data} quote={quote("101", 600)} levels={{}} onLevels={() => {}} />);
    const prices = ["101.5", "101.2", "101.8", "102.4", "102.1", "102.9"];
    prices.forEach((p, i) => rerender(
      <TugOfWar symbol="BTC/USD" step={STEP} data={data} quote={quote(p, 601 + i)} levels={{}} onLevels={() => {}} />));
    expect(screen.getByTestId("pressure-label")).toHaveTextContent("tick direction, 6 price changes");
    expect(screen.getByTestId("high-ghost")).toHaveTextContent("High 102.9");
    expect(screen.getByTestId("high-ghost")).toHaveTextContent("reached 10:06 into the round");
    expect(screen.getByTestId("recent-rounds")).toHaveTextContent("appear here");
    act(() => { vi.advanceTimersByTime(301_000); });
    const card = within(screen.getByTestId("recent-rounds")).getByTestId("round-card");
    expect(card).toHaveTextContent("+2.90%");
    expect(card).toHaveTextContent("O 100.00 · C 102.90");
    expect(card).toHaveTextContent("3.0× vol");
  });

  it("pins entry, stop and target levels and warns about an inconsistent stop", () => {
    const set = vi.fn();
    render(<TugOfWar symbol="BTC/USD" step={STEP} data={data} quote={null} levels={{ entry: 101, stop: 101.5, target: 150 }} onLevels={set} />);
    expect(screen.getByTestId("pin-entry")).toHaveTextContent("ENTRY 101");
    expect(screen.getByTestId("pin-target")).toHaveAttribute("data-off", "up");
    expect(screen.getByText(/wrong side of the entry for a long/)).toBeInTheDocument();
    expect(screen.getByText(/No live quote stream/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Stop-loss"), { target: { value: "99" } });
    expect(set).toHaveBeenCalledWith({ entry: 101, stop: 99, target: 150 });
  });

  it("refuses line series instead of inventing a bar", () => {
    render(<TugOfWar symbol="US10Y" step={86400} data={{ ...data, kind: "line", candles: [] }} quote={null} levels={{}} onLevels={() => {}} />);
    expect(screen.getByText(/needs OHLC candles/)).toBeInTheDocument();
    expect(screen.getByTestId("round-countdown")).toHaveTextContent("--:--");
  });
});
