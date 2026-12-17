import { useEffect, useRef, useState } from "react";
import { dispatch, setSocket } from "../realtime/bus";

export type StreamState = "connecting" | "live" | "reconnecting" | "offline";

export interface StreamInfo {
  state: StreamState;
  lastHeartbeat: Date | null;
  heartbeatSeq: number | null;
  reconnects: number;
}

/** Exponential back-off with full jitter, capped (mirrors the backend helper). */
export function backoffDelay(attempt: number, baseMs = 500, capMs = 15000, rand = Math.random) {
  return rand() * Math.min(capMs, baseMs * 2 ** attempt);
}

type SocketFactory = (url: string) => WebSocket;

// Must be a stable reference: it is an effect dependency, and a new function on every
// render would tear down and reopen the socket on every state update.
const defaultFactory: SocketFactory = (u) => new WebSocket(u);

export function useEventStream(
  enabled: boolean,
  makeSocket: SocketFactory = defaultFactory,
): StreamInfo {
  const [info, setInfo] = useState<StreamInfo>({
    state: "connecting", lastHeartbeat: null, heartbeatSeq: null, reconnects: 0,
  });
  const attempt = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = makeSocket(`${proto}://${location.host}/ws/events`);
      ws.onopen = () => {
        attempt.current = 0;
        setSocket(ws);
        setInfo((i) => ({ ...i, state: "live" }));
      };
      ws.onmessage = (e) => {
        try {
          const evt = JSON.parse(e.data as string);
          if (evt.type === "worker.heartbeat") {
            setInfo((i) => ({ ...i, lastHeartbeat: new Date(evt.ts), heartbeatSeq: evt.seq }));
          } else if (typeof evt.type === "string") {
            dispatch(evt);
          }
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        setSocket(null);
        if (closed) return;
        const delay = backoffDelay(attempt.current++);
        setInfo((i) => ({
          ...i,
          state: attempt.current > 6 ? "offline" : "reconnecting",
          reconnects: i.reconnects + 1,
        }));
        timer = setTimeout(connect, delay);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [enabled, makeSocket]);

  return info;
}
