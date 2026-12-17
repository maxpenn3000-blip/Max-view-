import { act, renderHook } from "@testing-library/react";
import { addInterest, onEvent } from "../realtime/bus";
import { backoffDelay, useEventStream } from "./useEventStream";

class FakeSocket {
  static last: FakeSocket;
  onopen?: () => void; onmessage?: (e: { data: string }) => void; onclose?: () => void;
  readyState = 1;
  sent: string[] = [];
  constructor(public url: string) { FakeSocket.last = this; }
  send(m: string) { this.sent.push(m); }
  close() {}
}

describe("backoffDelay", () => {
  it("grows exponentially and is capped", () => {
    expect(backoffDelay(0, 500, 15000, () => 1)).toBe(500);
    expect(backoffDelay(3, 500, 15000, () => 1)).toBe(4000);
    expect(backoffDelay(20, 500, 15000, () => 1)).toBe(15000);
    expect(backoffDelay(5, 500, 15000, () => 0)).toBe(0);
  });
});

describe("useEventStream", () => {
  it("goes live, records heartbeats and reconnects after a drop", () => {
    vi.useFakeTimers();
    const factory = (u: string) => new FakeSocket(u) as unknown as WebSocket;
    const { result } = renderHook(() => useEventStream(true, factory));
    expect(result.current.state).toBe("connecting");
    expect(FakeSocket.last.url).toMatch(/\/ws\/events$/);
    act(() => FakeSocket.last.onopen!());
    expect(result.current.state).toBe("live");
    act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "worker.heartbeat", ts: "2026-12-12T16:00:00Z", seq: 7 }) }));
    expect(result.current.heartbeatSeq).toBe(7);
    const first = FakeSocket.last;
    act(() => first.onclose!());
    expect(result.current.state).toBe("reconnecting");
    act(() => { vi.advanceTimersByTime(20000); });
    expect(FakeSocket.last).not.toBe(first);
    vi.useRealTimers();
  });

  it("keeps one socket across re-renders and heartbeat updates (no reconnect storm)", () => {
    const spy = vi.fn((u: string) => new FakeSocket(u) as unknown as WebSocket);
    vi.stubGlobal("WebSocket", function (this: unknown, u: string) { return spy(u); });
    const { result, rerender } = renderHook(() => useEventStream(true));
    act(() => FakeSocket.last.onopen!());
    for (let seq = 1; seq <= 5; seq++) {
      act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "worker.heartbeat", ts: "2026-12-12T16:00:00Z", seq }) }));
      rerender();
    }
    expect(result.current.heartbeatSeq).toBe(5);
    expect(spy).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });

  it("sends symbol interest on open, on change and again after reconnecting", () => {
    vi.useFakeTimers();
    const factory = (u: string) => new FakeSocket(u) as unknown as WebSocket;
    renderHook(() => useEventStream(true, factory));
    const release = addInterest("BTC/USD");
    act(() => FakeSocket.last.onopen!());
    expect(JSON.parse(FakeSocket.last.sent.at(-1)!)).toEqual({ op: "subscribe", symbols: ["BTC/USD"] });
    const releaseEur = addInterest("EUR/USD");
    expect(JSON.parse(FakeSocket.last.sent.at(-1)!).symbols).toEqual(["BTC/USD", "EUR/USD"]);
    releaseEur();
    const first = FakeSocket.last;
    act(() => first.onclose!());
    act(() => { vi.advanceTimersByTime(20000); });
    act(() => FakeSocket.last.onopen!());
    expect(FakeSocket.last).not.toBe(first);
    expect(JSON.parse(FakeSocket.last.sent.at(-1)!).symbols).toEqual(["BTC/USD"]);
    release();
    vi.useRealTimers();
  });

  it("dispatches quote and alert events to listeners", () => {
    const factory = (u: string) => new FakeSocket(u) as unknown as WebSocket;
    renderHook(() => useEventStream(true, factory));
    const seen: string[] = [];
    const off = onEvent((e) => seen.push(e.type));
    act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "quote", symbol: "X" }) }));
    act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "alert.triggered", id: 1 }) }));
    act(() => FakeSocket.last.onmessage!({ data: "not json" }));
    off();
    expect(seen).toEqual(["quote", "alert.triggered"]);
  });

  it("does not connect when disabled", () => {
    const factory = vi.fn();
    renderHook(() => useEventStream(false, factory));
    expect(factory).not.toHaveBeenCalled();
  });
});
