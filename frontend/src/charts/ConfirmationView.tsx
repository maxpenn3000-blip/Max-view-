import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { ConfirmationPayload, Detection, Evidence } from "../api/types";

const STATE_LABEL: Record<string, string> = {
  agree: "Related markets agree", disagree: "Related markets disagree", mixed: "Mixed evidence",
  missing_data: "Missing data", insufficient_evidence: "Insufficient evidence",
};
const EV_LABEL: Record<string, string> = {
  agree: "agrees", disagree: "disagrees", neutral: "no clear move", not_holding: "relationship not holding",
  insufficient_data: "too little data", missing_data: "no data",
};
const f2 = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(2));

function EvidenceRow({ e }: { e: Evidence }) {
  return (
    <li className={`ev ${e.state}`} data-state={e.state}>
      <span className={e.counted ? "counted" : ""}>{e.symbol}</span>{" "}
      <span className="muted">({e.expected_sign > 0 ? "moves with" : "moves against"}; {e.mechanism})</span>{" "}
      → <b>{EV_LABEL[e.state] ?? e.state}</b>{e.counted ? " · counted" : ""}
      {e.stats && (
        <div className="muted">
          n={e.stats.n} · r={f2(e.stats.correlation)} · β={f2(e.stats.beta)}
          {e.stats.lead_lag !== 0 && ` · lead/lag ${e.stats.lead_lag} bars (r=${f2(e.stats.lead_lag_corr)})`}
          {` · sub-windows ${e.stats.chunk_correlations.map(f2).join("/")}${e.stats.stable ? "" : " (unstable)"}`}
          {e.move_z !== null && ` · move z=${f2(e.move_z)}`}
          {e.feed_class && ` · ${e.source} ${e.feed_class}`}
        </div>
      )}
      <div className="muted">{e.note}</div>
    </li>
  );
}

/** Cross-market confirmation of one recorded detection. Fetched on demand: it loads several
 *  related series and writes an audit row. Independent of the TA engine that found the detection. */
export function ConfirmationView({ det }: { det: Detection }) {
  const [asked, setAsked] = useState(false);
  const q = useQuery({
    queryKey: ["confirmation", det.id],
    queryFn: () => api<ConfirmationPayload>(`/api/confirmation?detection_id=${encodeURIComponent(det.id)}`),
    enabled: asked, staleTime: 5 * 60_000,
  });
  if (det.direction === "neutral") {
    return <div className="confirm muted">Cross-market confirmation needs a bullish or bearish detection.</div>;
  }
  const c = q.data;
  return (
    <div className="confirm" data-testid="confirmation">
      {!asked && <button className="secondary sm" onClick={() => setAsked(true)}>Check related markets</button>}
      {q.isFetching && <p className="muted">Checking related markets at {det.detected_at.slice(0, 16).replace("T", " ")} UTC…</p>}
      {q.isError && <p className="error" role="alert">Confirmation failed: {(q.error as Error).message}</p>}
      {c && (
        <>
          <p><span className={`cstate ${c.state}`} data-state={c.state}>{STATE_LABEL[c.state] ?? c.state}</span>{" "}
            <span className="muted">as of {c.as_of.slice(0, 16).replace("T", " ")} UTC · run #{c.run_id}</span></p>
          <p>{c.summary}</p>
          {c.evidence.length > 0 && <ul className="ev-list">{c.evidence.map((e) => <EvidenceRow key={e.symbol} e={e} />)}</ul>}
          {c.limitations.length > 0 && (
            <><p><b>Limitations</b></p><ul>{c.limitations.map((l) => <li key={l}>{l}</li>)}</ul></>
          )}
          <p className="muted">One vote per independent group; same-exposure instruments are never counted
            as extra evidence. {c.engine_version} · {c.graph_version}. {c.disclaimer}</p>
        </>
      )}
    </div>
  );
}

interface RelPayload { symbol: string; group: string; timeframe: string; primary_note: string | null; relationships: Evidence[]; disclaimer: string }

/** The relationship graph for one symbol, with each edge's measured statistics (loaded on open). */
export function RelatedMarkets({ symbol, timeframe }: { symbol: string; timeframe: string }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ["relationships", symbol, timeframe],
    queryFn: () => api<RelPayload>(`/api/relationships?symbol=${encodeURIComponent(symbol)}&tf=${timeframe}`),
    enabled: open, staleTime: 5 * 60_000,
  });
  return (
    <details className="ap-modules" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="small">Related markets ({timeframe})</summary>
      {q.isFetching && <p className="muted small">Measuring relationships…</p>}
      {q.isError && <p className="error small">{(q.error as Error).message}</p>}
      {q.data && (
        <div className="small">
          {q.data.primary_note && <p className="muted">{q.data.primary_note}</p>}
          {q.data.relationships.length === 0 && <p className="muted">No relationships are defined for this market.</p>}
          <ul className="ev-list">{q.data.relationships.map((e) => (
            <li key={e.symbol} className="ev" data-state={e.state}>
              <b>{e.symbol}</b> <span className="muted">({e.expected_sign > 0 ? "+" : "−"} {e.mechanism})</span>{" "}
              → {e.state.replace("_", " ")}
              {e.stats && <span className="muted"> · n={e.stats.n} r={f2(e.stats.correlation)} β={f2(e.stats.beta)}</span>}
              {!e.stats && <div className="muted">{e.note}</div>}
            </li>
          ))}</ul>
        </div>
      )}
    </details>
  );
}
