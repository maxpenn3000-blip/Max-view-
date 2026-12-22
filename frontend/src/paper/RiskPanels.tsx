import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import type { PaperAccountPayload, RiskEventRow, RiskSettingsValues } from "../api/types";
import { Checks } from "./Checks";

const FIELDS: { key: keyof RiskSettingsValues; label: string; help: string; kind: "num" | "bool" | "text" }[] = [
  { key: "max_risk_per_trade_pct", label: "Max risk per trade (%)", help: "Loss if the stop is hit, incl. slippage and fees, as % of equity", kind: "num" },
  { key: "max_daily_loss_pct", label: "Max daily loss (%)", help: "Breach locks out new positions until the session resets", kind: "num" },
  { key: "max_open_positions", label: "Max open positions", help: "Open positions + working entry orders", kind: "num" },
  { key: "require_stop_loss", label: "Require a stop-loss", help: "Every entry needs a protective stop; it cannot be removed", kind: "bool" },
  { key: "allow_delayed_quotes", label: "Allow fills on delayed quotes", help: "Off: fills only on real-time quotes", kind: "bool" },
  { key: "max_quote_age_seconds", label: "Max quote age (s)", help: "Older quotes are treated as no quote (market closed / stream down)", kind: "num" },
  { key: "slippage_bps", label: "Slippage (bps)", help: "Adverse, on market and stop fills", kind: "num" },
  { key: "model_spread_bps", label: "Modelled spread (bps)", help: "Only when a source sends no bid/ask; such fills are labelled", kind: "num" },
  { key: "fee_bps", label: "Fees (bps of notional)", help: "Charged on every fill", kind: "num" },
  { key: "session_reset", label: "Session reset (HH:MM)", help: "Daily-loss and lockouts reset at this local time", kind: "text" },
  { key: "session_timezone", label: "Session time zone", help: "IANA name, e.g. America/New_York", kind: "text" },
];
const CLASSES = ["forex", "stock", "etf", "future", "commodity", "index", "crypto"];

export function RiskRules({ acct }: { acct: PaperAccountPayload }) {
  const qc = useQueryClient();
  const st = acct.settings;
  const [form, setForm] = useState<RiskSettingsValues>(st.values);
  const [lockNote, setLockNote] = useState("");
  const [balance, setBalance] = useState(acct.account.starting_balance);
  const [confirmReset, setConfirmReset] = useState(false);
  useEffect(() => setForm(st.values), [JSON.stringify(st.values)]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: () => api<{ applied: string[]; scheduled: string[]; effective_at: string | null; message: string }>(
      "/api/risk/settings", { method: "PUT", body: JSON.stringify(form) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["paper"] }),
  });
  const lock = useMutation({
    mutationFn: () => api("/api/risk/lockout", { method: "POST", body: JSON.stringify({ note: lockNote || null }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["paper"] }),
  });
  const reset = useMutation({
    mutationFn: () => api("/api/paper/reset", { method: "POST", body: JSON.stringify({ starting_balance: balance }) }),
    onSuccess: () => { setConfirmReset(false); qc.invalidateQueries(); },
  });
  const set = (k: keyof RiskSettingsValues, v: unknown) => setForm((f) => ({ ...f, [k]: v }));

  return (
    <div className="risk-rules">
      <form className="card" aria-label="Risk settings" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <div className="card-head"><h2>Risk rules</h2><span className="muted small">enforced by the server on every order</span></div>
        <p className="small muted">Tighter values apply immediately. Looser values (and session-time
          changes) wait until the next session reset, so a limit can't be relaxed in the middle of a bad day.</p>
        {st.pending && (
          <p className="tag warn" data-testid="pending-settings">
            Scheduled for {st.pending_from ? new Date(st.pending_from).toLocaleString() : "the session reset"}:{" "}
            {Object.entries(st.pending).map(([k, v]) => `${k} → ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(", ")}
          </p>
        )}
        <div className="settings-grid">
          {FIELDS.map((f) => (
            <label key={f.key} className={`field ${f.kind === "bool" ? "check" : ""}`} title={f.help}>
              {f.kind === "bool" ? (
                <><input type="checkbox" aria-label={f.label} checked={Boolean(form[f.key])}
                         onChange={(e) => set(f.key, e.target.checked)} /><span>{f.label}</span></>
              ) : (
                <><span>{f.label}</span>
                  <input aria-label={f.label} value={String(form[f.key] ?? "")}
                         inputMode={f.kind === "num" ? "decimal" : undefined}
                         onChange={(e) => set(f.key, f.key === "max_open_positions" || f.key === "max_quote_age_seconds"
                           ? Number(e.target.value) : e.target.value)} /></>
              )}
              <small className="muted">{f.help}</small>
            </label>
          ))}
        </div>
        <fieldset className="exposure">
          <legend>Max exposure by asset class (% of equity, notional)</legend>
          {CLASSES.map((c) => (
            <label key={c} className="field"><span>{c}</span>
              <input aria-label={`Exposure ${c}`} inputMode="decimal" value={form.max_exposure_pct[c] ?? ""}
                     onChange={(e) => set("max_exposure_pct", { ...form.max_exposure_pct, [c]: e.target.value })} />
            </label>
          ))}
        </fieldset>
        <button disabled={save.isPending}>Save risk rules</button>
        {save.data && <p className="small ok-text" role="status">{save.data.message}</p>}
        {save.error && <p className="error small" role="alert">{(save.error as Error).message}</p>}
      </form>

      <div className="card">
        <div className="card-head"><h2>Lock myself out</h2></div>
        <p className="small muted">Blocks new positions and cancels working entry orders until the session
          resets ({new Date(acct.session.end).toLocaleString()}). It cannot be lifted early, by design.
          Closing positions stays possible.</p>
        <div className="inline-form">
          <input aria-label="Lockout note" placeholder="Why (optional)" value={lockNote} maxLength={200}
                 onChange={(e) => setLockNote(e.target.value)} />
          <button className="danger sm" disabled={!!acct.lockout || lock.isPending} onClick={() => lock.mutate()}>
            {acct.lockout ? "Locked out" : "Lock out until reset"}</button>
        </div>
      </div>

      <div className="card">
        <div className="card-head"><h2>Reset account</h2></div>
        <p className="small muted">Archives this account (its history stays in the database) and opens a new
          one. Refused while positions are open or a lockout is active.</p>
        <div className="inline-form">
          <label>Starting balance (USD) <input aria-label="Starting balance" value={balance}
                                                onChange={(e) => setBalance(e.target.value)} /></label>
          {!confirmReset ? <button className="secondary sm" onClick={() => setConfirmReset(true)}>Reset…</button>
            : <button className="danger sm" disabled={reset.isPending} onClick={() => reset.mutate()}>Confirm reset</button>}
        </div>
        {reset.error && <p className="error small" role="alert">
          {reset.error instanceof ApiError ? reset.error.message : String(reset.error)}</p>}
      </div>
    </div>
  );
}

export function RiskLog() {
  const [open, setOpen] = useState<number | null>(null);
  const ev = useQuery({
    queryKey: ["paper", "events"],
    queryFn: () => api<RiskEventRow[]>("/api/risk/events?limit=200"),
    refetchInterval: 10_000,
  });
  const rows = ev.data ?? [];
  return (
    <div className="card" data-testid="risk-log">
      <div className="card-head"><h2>Risk decisions</h2>
        <span className="muted small">append-only: every decision, accepted or rejected</span></div>
      {!rows.length ? <p className="muted">No decisions yet.</p> : (
        <table className="table">
          <thead><tr><th>Time</th><th>Event</th><th>Symbol</th><th>Decision</th><th /></tr></thead>
          <tbody>{rows.flatMap((e) => {
            const r = [(
              <tr key={e.id} data-kind={e.kind}>
                <td className="small muted">{new Date(e.ts).toLocaleString()}</td>
                <td><code>{e.kind}</code></td>
                <td>{e.symbol ?? ""}</td>
                <td className={e.accepted === false ? "error" : ""}>{e.message}</td>
                <td>{e.checks.length > 0 && (
                  <button className="secondary sm" aria-expanded={open === e.id}
                          onClick={() => setOpen(open === e.id ? null : e.id)}>{e.checks.length} checks</button>)}</td>
              </tr>
            )];
            if (open === e.id) r.push(<tr key={`${e.id}-c`} className="row-editor"><td colSpan={5}><Checks checks={e.checks} /></td></tr>);
            return r;
          })}</tbody>
        </table>
      )}
    </div>
  );
}
