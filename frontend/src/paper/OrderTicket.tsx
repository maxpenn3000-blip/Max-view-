import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { Instrument, OrderResult, OrderSide, OrderType, SizeSuggestion } from "../api/types";
import { fmtPrice } from "../charts/data";
import { FeedBadge } from "../components/FeedBadge";
import { useQuote } from "../realtime/useQuote";
import { Checks } from "./Checks";
import { StopInput, type StopMode, type TrailKind, trailBody, trailText } from "./Trail";
import { money, newClientId, num } from "./usePaper";

export interface TicketDefaults {
  symbol?: string;
  side?: OrderSide;
  stop_loss?: string;
  take_profit?: string;
  entry?: string;
  detection_id?: string;
  note?: string;
}

const TYPES: { id: OrderType; label: string }[] = [
  { id: "market", label: "Market" }, { id: "limit", label: "Limit" },
  { id: "stop", label: "Stop" }, { id: "stop_limit", label: "Stop-limit" },
];

const clean = (v: string) => (v.trim() === "" ? null : v.trim());

/** Order entry. The browser never decides whether an order is allowed: the server's risk
 * engine runs every check and the response lists them. */
export function OrderTicket({ defaults }: { defaults: TicketDefaults }) {
  const qc = useQueryClient();
  const [symbol, setSymbol] = useState(defaults.symbol ?? "BTC/USD");
  const [draft, setDraft] = useState(defaults.symbol ?? "BTC/USD");
  const [side, setSide] = useState<OrderSide>(defaults.side ?? "buy");
  const [type, setType] = useState<OrderType>(defaults.entry ? "limit" : "market");
  const [qty, setQty] = useState("");
  const [limit, setLimit] = useState(defaults.entry ?? "");
  const [stop, setStop] = useState("");
  const [sl, setSl] = useState(defaults.stop_loss ?? "");
  const [stopMode, setStopMode] = useState<StopMode>("fixed");
  const [trailKind, setTrailKind] = useState<TrailKind>("amount");
  const [trailValue, setTrailValue] = useState("");
  const [tp, setTp] = useState(defaults.take_profit ?? "");
  const [note, setNote] = useState(defaults.note ?? "");
  const [riskPct, setRiskPct] = useState("");
  const clientId = useRef(newClientId());
  const quote = useQuote(symbol);

  const search = useQuery({
    queryKey: ["search", draft.trim()],
    queryFn: () => api<Instrument[]>(`/api/instruments?q=${encodeURIComponent(draft.trim())}`),
    enabled: draft.trim().length >= 1,
    staleTime: 60_000,
  });

  const needLimit = type === "limit" || type === "stop_limit";
  const needStop = type === "stop" || type === "stop_limit";
  const trailing = stopMode === "trailing" ? trailBody(trailKind, trailValue) : null;
  const stopLoss = stopMode === "fixed" ? clean(sl) : null;

  const sizeM = useMutation({
    mutationFn: () => api<SizeSuggestion>("/api/paper/size", {
      method: "POST",
      body: JSON.stringify({
        symbol, side, stop: stopLoss, trailing_stop: trailing,
        // the server derives the expected fill (incl. slippage) from the order itself
        type, limit_price: needLimit ? clean(limit) : null, stop_price: needStop ? clean(stop) : null,
        risk_pct: clean(riskPct),
      }),
    }),
    onSuccess: (r) => setQty(String(Number(r.qty))),
  });

  const submit = useMutation({
    mutationFn: () => api<OrderResult>("/api/paper/orders", {
      method: "POST",
      body: JSON.stringify({
        symbol, side, type, qty: clean(qty),
        limit_price: needLimit ? clean(limit) : null,
        stop_price: needStop ? clean(stop) : null,
        stop_loss: stopLoss, trailing_stop: trailing, take_profit: clean(tp),
        client_order_id: clientId.current,
        detection_id: defaults.detection_id ?? null, note: clean(note),
      }),
    }),
    onSuccess: () => {
      // A decided order gets a fresh id; a network failure keeps it, so a retry is idempotent.
      clientId.current = newClientId();
      qc.invalidateQueries({ queryKey: ["paper"] });
    },
  });

  const res = submit.data;
  const err = submit.error instanceof ApiError ? submit.error.message : submit.error ? String(submit.error) : null;
  const bid = quote?.bid ?? quote?.last;
  const ask = quote?.ask ?? quote?.last;

  return (
    <form className="card ticket" aria-label="Order ticket"
          onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}>
      <div className="card-head"><h2>Order ticket</h2><span className="tag warn">PAPER</span></div>
      <label className="field">
        <span>Symbol</span>
        <input aria-label="Ticket symbol" list="ticket-symbols" value={draft}
               onChange={(e) => setDraft(e.target.value)}
               onBlur={() => setSymbol(draft.trim().toUpperCase() || symbol)}
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); setSymbol(draft.trim().toUpperCase()); } }} />
        <datalist id="ticket-symbols">
          {search.data?.slice(0, 15).map((i) => <option key={i.symbol} value={i.symbol}>{i.name}</option>)}
        </datalist>
      </label>
      <div className="ticket-quote" data-testid="ticket-quote">
        {quote ? (
          <>
            <span>Bid <b>{fmtPrice(bid)}</b></span><span>Ask <b>{fmtPrice(ask)}</b></span>
            <FeedBadge feed={quote.feed_class} delaySeconds={quote.delay_seconds} />
            <span className="muted small">{quote.source} · {new Date(quote.as_of).toLocaleTimeString()}</span>
          </>
        ) : <span className="muted small">Waiting for a live quote for {symbol}… Orders need one.</span>}
      </div>
      <div className="seg" role="group" aria-label="Side">
        <button type="button" className={side === "buy" ? "on buy" : ""} aria-pressed={side === "buy"}
                onClick={() => setSide("buy")}>Buy</button>
        <button type="button" className={side === "sell" ? "on sell" : ""} aria-pressed={side === "sell"}
                onClick={() => setSide("sell")}>Sell</button>
      </div>
      <div className="seg" role="group" aria-label="Order type">
        {TYPES.map((t) => (
          <button key={t.id} type="button" className={type === t.id ? "on" : ""} aria-pressed={type === t.id}
                  onClick={() => setType(t.id)}>{t.label}</button>
        ))}
      </div>
      <div className="ticket-grid">
        {needStop && <label className="field"><span>Stop price</span>
          <input aria-label="Stop price" inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)} /></label>}
        {needLimit && <label className="field"><span>Limit price</span>
          <input aria-label="Limit price" inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} /></label>}
        <StopInput id="Stop-loss" mode={stopMode} onMode={setStopMode} fixed={sl} onFixed={setSl}
                   kind={trailKind} onKind={setTrailKind} value={trailValue} onValue={setTrailValue} />
        <label className="field"><span>Take-profit</span>
          <input aria-label="Take-profit" inputMode="decimal" value={tp} onChange={(e) => setTp(e.target.value)} /></label>
        <label className="field"><span>Quantity</span>
          <input aria-label="Quantity" inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} /></label>
        <label className="field"><span>Risk % (≤ your limit)</span>
          <input aria-label="Risk percent" inputMode="decimal" placeholder="limit" value={riskPct}
                 onChange={(e) => setRiskPct(e.target.value)} /></label>
      </div>
      {trailing && (
        <p className="small muted" data-testid="trail-hint">
          Stop {trailText(trailing)} behind the {side === "buy" ? "highest bid" : "lowest ask"} after the fill:
          it starts that far from the fill, only tightens, and moves on live quotes only.
        </p>
      )}
      <button type="button" className="secondary sm" disabled={!(stopLoss || trailing) || sizeM.isPending}
              onClick={() => sizeM.mutate()}>Size from stop-loss</button>
      {sizeM.data && (
        <p className="small muted" data-testid="size-result">
          {trailing && <>Trailing stop starts at {num(sizeM.data.stop)}. </>}
          {num(sizeM.data.qty)} units risks {money(sizeM.data.risk_at_qty)} of a {money(sizeM.data.risk_budget)} budget
          ({num(sizeM.data.risk_pct, 2)}% of {money(sizeM.data.equity)}) · {sizeM.data.note}
        </p>
      )}
      {sizeM.error && <p className="error small">{(sizeM.error as Error).message}</p>}
      <label className="field"><span>Reason / setup (saved with the trade)</span>
        <input aria-label="Order note" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      {defaults.detection_id && <p className="small muted">Linked detection: <code>{defaults.detection_id}</code></p>}
      <button type="submit" className={`submit ${side}`} disabled={submit.isPending || !clean(qty)}>
        {submit.isPending ? "Checking…" : `${side === "buy" ? "Buy" : "Sell"} ${qty || ""} ${symbol}`}
      </button>
      {err && <p className="error small" role="alert">{err}</p>}
      {res && (
        <div className={`decision ${res.ok ? "ok" : "rejected"}`} role="status" data-testid="order-decision">
          <b>{res.ok ? "Accepted" : "Rejected"}</b> · {res.message}
          {res.duplicate && <span className="muted small"> (duplicate submission ignored)</span>}
          <Checks checks={res.checks} />
        </div>
      )}
    </form>
  );
}
