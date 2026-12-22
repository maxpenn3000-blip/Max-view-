import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { OrderSide, PaperFill, PaperOrder, PaperStats } from "../api/types";
import { fmtPrice } from "../charts/data";
import { EquityCurve } from "../paper/EquityCurve";
import { OrderTicket } from "../paper/OrderTicket";
import { PositionsTable, WorkingOrders } from "../paper/Positions";
import { RiskLog, RiskRules } from "../paper/RiskPanels";
import { money, num, signClass, usePaperAccount, usePaperEvents } from "../paper/usePaper";

const TABS = ["positions", "history", "risk-log", "rules"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABEL: Record<Tab, string> = {
  positions: "Positions & orders", history: "Fills & orders", "risk-log": "Risk log", rules: "Risk rules",
};

function Tile({ label, value, cls, sub, testid }: { label: string; value: string; cls?: string; sub?: string; testid?: string }) {
  return (
    <div className="tile" data-testid={testid}>
      <div className="tile-label">{label}</div>
      <div className={`tile-value ${cls ?? ""}`}>{value}</div>
      {sub && <div className="tile-sub muted small">{sub}</div>}
    </div>
  );
}

function LossMeter({ loss, limit }: { loss: number; limit: number }) {
  const pct = limit > 0 ? Math.min(100, (loss / limit) * 100) : 0;
  return (
    <div className="tile" data-testid="daily-loss">
      <div className="tile-label">Session loss vs limit</div>
      <div className="tile-value">{money(loss)} <span className="muted small">of {money(limit)}</span></div>
      <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)}
           aria-label="Share of the daily loss limit used">
        <div className={`meter-fill ${pct >= 80 ? "hot" : pct >= 50 ? "warm" : ""}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function History() {
  const fills = useQuery({ queryKey: ["paper", "fills"], queryFn: () => api<PaperFill[]>("/api/paper/fills?limit=200") });
  const orders = useQuery({ queryKey: ["paper", "orders", "all"], queryFn: () => api<PaperOrder[]>("/api/paper/orders?limit=200") });
  return (
    <>
      <div className="card">
        <div className="card-head"><h2>Fills</h2><span className="muted small">each priced from the quote shown</span></div>
        {!fills.data?.length ? <p className="muted">No fills yet.</p> : (
          <table className="table" aria-label="Fills">
            <thead><tr><th>Time</th><th>Symbol</th><th>Side</th><th className="num">Qty</th><th className="num">Price</th>
              <th>Quote used</th><th className="num">Realized</th><th className="num">Fee</th></tr></thead>
            <tbody>{fills.data.map((f) => (
              <tr key={f.id}>
                <td className="small muted">{new Date(f.ts).toLocaleString()}</td><td>{f.symbol}</td><td>{f.side}</td>
                <td className="num">{num(f.qty)}</td><td className="num">{fmtPrice(f.price)}</td>
                <td className="small">{f.quote.bid ? `${fmtPrice(f.quote.bid)} / ${fmtPrice(f.quote.ask)}` : `last ${fmtPrice(f.quote.last)}`}
                  {" · "}{f.quote.source} {f.quote.feed_class}
                  {f.basis === "modelled" && <span className="tag warn" title="No bid/ask: spread modelled around the last price">modelled spread</span>}
                  {Number(f.slippage_bps) > 0 && <span className="muted"> +{Number(f.slippage_bps)}bps slip</span>}</td>
                <td className={`num ${signClass(f.realized_pnl)}`}>{f.realized_pnl ? money(f.realized_pnl, true) : "—"}</td>
                <td className="num">{money(f.fee)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
      <div className="card">
        <div className="card-head"><h2>Orders</h2></div>
        {!orders.data?.length ? <p className="muted">No orders yet.</p> : (
          <table className="table" aria-label="Order history">
            <thead><tr><th>Time</th><th>Symbol</th><th>Role</th><th>Side / type</th><th className="num">Qty</th><th>Status</th><th>Reason</th></tr></thead>
            <tbody>{orders.data.map((o) => (
              <tr key={o.id} data-status={o.status}>
                <td className="small muted">{new Date(o.created_at).toLocaleString()}</td><td>{o.symbol}</td>
                <td>{o.role.replace("_", "-")}</td><td>{o.side} {o.type.replace("_", "-")}</td>
                <td className="num">{num(o.qty)}</td>
                <td><span className={`tag status-${o.status}`}>{o.status}</span></td>
                <td className="small muted">{o.reason ?? o.note ?? ""}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </>
  );
}

export function Paper() {
  usePaperEvents();
  const [params, setParams] = useSearchParams();
  const tab = (TABS as readonly string[]).includes(params.get("tab") ?? "") ? (params.get("tab") as Tab) : "positions";
  const acct = usePaperAccount();
  const stats = useQuery({ queryKey: ["paper", "stats"], queryFn: () => api<PaperStats>("/api/paper/stats"), refetchInterval: 30_000 });
  const a = acct.data;
  const defaults = {
    symbol: params.get("symbol") ?? undefined,
    side: (params.get("side") as OrderSide | null) ?? undefined,
    stop_loss: params.get("sl") ?? undefined,
    take_profit: params.get("tp") ?? undefined,
    entry: params.get("entry") ?? undefined,
    detection_id: params.get("detection") ?? undefined,
    note: params.get("note") ?? undefined,
  };

  return (
    <section className="paper-page">
      <h1 className="page-title">Paper Trading <span className="tag warn">SIMULATED · NO REAL ORDERS</span></h1>
      {acct.error && <p className="error">Cannot load the paper account: {(acct.error as Error).message}</p>}
      {a?.lockout && (
        <div className="banner danger" role="alert" data-testid="lockout-banner">
          <b>{a.lockout.reason === "daily_loss" ? "Daily-loss lockout" : "Self-imposed lockout"}</b> · {a.lockout.message}{" "}
          Until {new Date(a.lockout.until).toLocaleString()}. Exits remain available.
        </div>
      )}
      {a && (
        <div className="tiles">
          <Tile label="Equity" value={money(a.account.equity)} testid="equity"
                sub={`start ${money(a.account.starting_balance)}`} />
          <Tile label="Cash" value={money(a.account.cash)} />
          <Tile label="Unrealized" value={money(a.account.unrealized, true)} cls={signClass(a.account.unrealized)}
                sub={a.valuation_note ?? undefined} />
          <Tile label="Session realized" value={money(a.session.realized, true)} cls={signClass(a.session.realized)}
                sub={`since ${new Date(a.session.start).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}`} />
          <LossMeter loss={Number(a.session.loss)} limit={Number(a.session.loss_limit)} />
          <Tile label="Open / limit" value={`${a.open_count} / ${a.settings.values.max_open_positions}`}
                sub={`risk ${a.settings.values.max_risk_per_trade_pct}% per trade`} />
          {stats.data && (
            <Tile label="Closed trades" value={String(stats.data.trades)}
                  sub={stats.data.trades ? `win ${num(stats.data.win_rate, 1)}% · PF ${stats.data.profit_factor ? num(stats.data.profit_factor, 2) : "n/a"} · avg ${stats.data.avg_r ? num(stats.data.avg_r, 2) + "R" : "n/a"}` : "none yet"} />
          )}
        </div>
      )}
      <div className="paper-grid">
        <OrderTicket key={JSON.stringify(defaults)} defaults={defaults} />
        <EquityCurve />
      </div>
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""}
                  onClick={() => { params.set("tab", t); setParams(params, { replace: true }); }}>{TAB_LABEL[t]}</button>
        ))}
      </div>
      {tab === "positions" && a && (
        <>
          <div className="card"><div className="card-head"><h2>Open positions</h2>
            {a.stale_marks.length > 0 && <span className="tag warn">no fresh quote: {a.stale_marks.join(", ")}</span>}</div>
            <PositionsTable positions={a.positions} /></div>
          <div className="card"><div className="card-head"><h2>Working orders</h2>
            <span className="muted small">executed by the worker on live quotes</span></div><WorkingOrders /></div>
        </>
      )}
      {tab === "history" && <History />}
      {tab === "risk-log" && <RiskLog />}
      {tab === "rules" && a && <RiskRules acct={a} />}
    </section>
  );
}
