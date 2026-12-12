import { act, renderHook } from "@testing-library/react";
import { backoffDelay, useEventStream } from "./useEventStream";

class FakeSocket {
  static last: FakeSocket;
  onopen?: () => void; onmessage?: (e: { data: string }) => void; onclose?: () => void;
  constructor(public url: string) { FakeSocket.last = this; }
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

  it("does not connect when disabled", () => {
    const factory = vi.fn();
    renderHook(() => useEventStream(false, factory));
    expect(factory).not.toHaveBeenCalled();
  });
});
