/**
 * Browser-side event bus for the single /ws/events socket.
 *
 * - Components listen for events (quotes, alert triggers) without owning a socket.
 * - Components declare which symbols they show (ref-counted); the bus tells the server,
 *   and re-sends the full set after every reconnect.
 */

export interface QuoteEvent {
  type: "quote";
  symbol: string;
  bid: string | null;
  ask: string | null;
  last: string | null;
  source: string;
  feed_class: "realtime" | "delayed" | "historical" | "simulated";
  delay_seconds: number;
  as_of: string;
  note: string | null;
}

export interface AlertTriggeredEvent {
  type: "alert.triggered";
  id: number;
  symbol: string;
  direction: "above" | "below";
  level: string;
  price: string;
  source: string;
  feed_class: string;
  as_of: string;
}

export type BusEvent = QuoteEvent | AlertTriggeredEvent | { type: string; [k: string]: unknown };
type Listener = (e: BusEvent) => void;
const OPEN = 1; // WebSocket.OPEN

const listeners = new Set<Listener>();
const interest = new Map<string, number>();
let socket: WebSocket | null = null;

export function onEvent(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function dispatch(e: BusEvent) {
  for (const fn of [...listeners]) {
    try {
      fn(e);
    } catch {
      /* one faulty listener must not break the others */
    }
  }
}

function sendInterest() {
  if (socket && socket.readyState === OPEN) {
    socket.send(JSON.stringify({ op: "subscribe", symbols: [...interest.keys()].sort() }));
  }
}

export function setSocket(ws: WebSocket | null) {
  socket = ws;
  sendInterest();
}

export function addInterest(symbol: string): () => void {
  interest.set(symbol, (interest.get(symbol) ?? 0) + 1);
  if (interest.get(symbol) === 1) sendInterest();
  return () => {
    const n = (interest.get(symbol) ?? 1) - 1;
    if (n <= 0) {
      interest.delete(symbol);
      sendInterest();
    } else interest.set(symbol, n);
  };
}

export function currentInterest(): string[] {
  return [...interest.keys()].sort();
}
