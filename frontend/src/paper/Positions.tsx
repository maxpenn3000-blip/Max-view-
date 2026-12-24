import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { OrderResult, PaperOrder, PaperPosition } from "../api/types";
import { fmtPrice } from "../charts/data";
import { Checks } from "./Checks";
import { StopInput, type StopMode, type TrailKind, trailBody, trailText } from "./Trail";
import { money, num, signClass } from "./usePaper";

const ago = (iso: string) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  return s < 60 ? `${Math.round(s)}s` : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;
};

function PositionRow({ p }: { p: PaperPosition }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"view" | "edit" | "close">("view");
  const [sl, setSl] = useState(p.stop_loss ?? "");
  const [stopMode, setStopMode] = useState<StopMode>(p.trailing_stop ? "trailing" : "fixed");
  const [trailKind, setTrailKind] = useState<TrailKind>(p.trailing_stop?.kind ?? "amount");
  const [trailValue, setTrailValue] = useState(p.trailing_stop ? String(Number(p.trailing_stop.value)) : "");
  const [tp, setTp] = useState(p.take_profit ?? "");
  const [part, setPart] = useState("");
  const [result, setResult] = useState<OrderResult | null>(null);
  const done = (r: OrderResult) => {
    setResult(r);
    if (r.ok) setMode("view");
    qc.invalidateQueries({ queryKey: ["paper"] });
  };
  const close = useMutation({
    mutationFn: (qty: string | null) => api<OrderResult>(`/api/paper/positions/${p.id}/close`, {
      method: "POST", body: JSON.stringify({ qty }),
    }),
    onSuccess: done,
  });
  const modify = useMutation({
    mutationFn: () => api<OrderResult>(`/api/paper/positions/${p.id}`, {
      method: "PATCH",
      // Re-sending the trail the stop already has keeps it where it is (the server decides).
      body: JSON.stringify(stopMode === "trailing"
        ? { trailing_stop: trailBody(trailKind, trailValue), take_profit: tp.trim() || null }
        : { stop_loss: sl.trim() || null, take_profit: tp.trim() || null }),
    }),
    onSuccess: done,
  });
  return (
    <>
      <tr data-position={p.symbol}>
        <td><Link to={`/charts?symbol=${encodeURIComponent(p.symbol)}`}>{p.symbol}</Link></td>
        <td><span className={`side ${p.side}`}>{p.side}</span></td>
        <td className="num">{num(p.qty)}</td>
        <td className="num">{fmtPrice(p.entry_price)}</td>
        <td className="num" title={`${p.mark_source} · ${p.mark_at ? new Date(p.mark_at).toLocaleTimeString() : ""}`}>
          {fmtPrice(p.mark)}{p.mark_stale && <span className="tag warn" title="No fresh quote: last known price">stale {p.mark_at ? ago(p.mark_at) : ""}</span>}
        </td>
        <td className={`num ${signClass(p.unrealized)}`}>{money(p.unrealized, true)}
          {p.open_r != null && <span className="muted small"> {Number(p.open_r) > 0 ? "+" : ""}{p.open_r}R</span>}</td>
        <td className="num">{p.stop_loss ? fmtPrice(p.stop_loss) : <span className="warn-text">none</span>}
          {p.trailing_stop && (
            <span className="tag trail" data-testid="trail-tag"
                  title={`Best ${p.side === "long" ? "bid" : "ask"} so far: ${fmtPrice(p.trailing_stop.best_price)}`}>
              {trailText(p.trailing_stop)}</span>
          )}</td>
        <td className="num">{p.take_profit ? fmtPrice(p.take_profit) : "—"}</td>
        <td className="row-actions">
          <button className="secondary sm" onClick={() => setMode(mode === "edit" ? "view" : "edit")}>Edit</button>
          <button className="secondary sm" onClick={() => setMode(mode === "close" ? "view" : "close")}>Close…</button>
        </td>
      </tr>
      {mode !== "view" && (
        <tr className="row-editor"><td colSpan={9}>
          {mode === "edit" ? (
            <form className="inline-form" onSubmit={(e) => { e.preventDefault(); modify.mutate(); }}>
              <StopInput id={`Stop-loss for ${p.symbol}`} mode={stopMode} onMode={setStopMode} fixed={sl} onFixed={setSl}
                         kind={trailKind} onKind={setTrailKind} value={trailValue} onValue={setTrailValue} />
              <label>Take-profit <input aria-label={`Take-profit for ${p.symbol}`} value={tp} onChange={(e) => setTp(e.target.value)} /></label>
              <button className="sm" disabled={modify.isPending}>Save levels</button>
              <span className="muted small">Widening a stop is re-checked against your risk limit. A new
                trailing stop starts from the current {p.side === "long" ? "bid" : "ask"} and only tightens.</span>
            </form>
          ) : (
            <div className="inline-form">
              <button className="sm danger" disabled={close.isPending} onClick={() => close.mutate(null)}>
                Close all {num(p.qty)} at market</button>
              <label>or part <input aria-label={`Close quantity for ${p.symbol}`} value={part}
                                    onChange={(e) => setPart(e.target.value)} placeholder="qty" /></label>
              <button className="secondary sm" disabled={!part.trim() || close.isPending}
                      onClick={() => close.mutate(part.trim())}>Close part</button>
              <span className="muted small">Fills at the live bid/ask. Allowed even during a lockout.</span>
            </div>
          )}
        </td></tr>
      )}
      {result && !result.ok && (
        <tr className="row-editor"><td colSpan={9}>
          <div className="decision rejected" role="alert"><b>Rejected</b> · {result.message}
            <Checks checks={result.checks.filter((c) => !c.passed)} /></div>
        </td></tr>
      )}
    </>
  );
}

export function PositionsTable({ positions }: { positions: PaperPosition[] }) {
  if (!positions.length) return <p className="muted">No open positions.</p>;
  return (
    <table className="table" aria-label="Open positions">
      <thead><tr><th>Symbol</th><th>Side</th><th className="num">Qty</th><th className="num">Entry</th>
        <th className="num">Mark</th><th className="num">Unrealized</th><th className="num">Stop</th>
        <th className="num">Target</th><th /></tr></thead>
      <tbody>{positions.map((p) => <PositionRow key={p.id} p={p} />)}</tbody>
    </table>
  );
}

const ROLE: Record<PaperOrder["role"], string> = {
  entry: "entry", stop_loss: "stop-loss", take_profit: "take-profit", close: "close",
};

export function WorkingOrders() {
  const qc = useQueryClient();
  const orders = useQuery({
    queryKey: ["paper", "orders", "working"],
    queryFn: () => api<PaperOrder[]>("/api/paper/orders?status=working"),
    refetchInterval: 5000,
  });
  const [msg, setMsg] = useState<string | null>(null);
  const cancel = useMutation({
    mutationFn: (id: string) => api<OrderResult>(`/api/paper/orders/${id}`, { method: "DELETE" }),
    onSuccess: (r) => { setMsg(r.ok ? null : r.message); qc.invalidateQueries({ queryKey: ["paper"] }); },
  });
  const rows = orders.data ?? [];
  if (!rows.length) return <p className="muted">No working orders.</p>;
  return (
    <>
      {msg && <p className="error small" role="alert">{msg}</p>}
      <table className="table" aria-label="Working orders">
        <thead><tr><th>Symbol</th><th>Role</th><th>Side</th><th>Type</th><th className="num">Qty</th>
          <th className="num">Stop</th><th className="num">Limit</th><th>Placed</th><th /></tr></thead>
        <tbody>{rows.map((o) => (
          <tr key={o.id} data-order-role={o.role}>
            <td>{o.symbol}</td><td>{ROLE[o.role]}</td><td>{o.side}</td>
            <td>{o.type.replace("_", "-")}{o.armed && <span className="tag">armed</span>}
              {o.trailing && <span className="tag trail">{trailText(o.trailing)}</span>}</td>
            <td className="num">{num(o.qty)}</td><td className="num">{fmtPrice(o.stop_price)}</td>
            <td className="num">{fmtPrice(o.limit_price)}</td>
            <td className="small muted">{new Date(o.created_at).toLocaleString()}</td>
            <td><button className="secondary sm" onClick={() => cancel.mutate(o.id)}>Cancel</button></td>
          </tr>
        ))}</tbody>
      </table>
    </>
  );
}
