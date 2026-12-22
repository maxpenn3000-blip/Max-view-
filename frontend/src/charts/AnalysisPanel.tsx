import type { AnalysisConf, AnalysisModule, AnalysisPayload, Detection } from "../api/types";
import { ANALYSIS_MODULES } from "../api/types";
import { Link } from "react-router-dom";
import { ConfirmationView, RelatedMarkets } from "./ConfirmationView";
import { fmtPrice } from "./data";
import { shortKind, statusAt } from "./geometry";

const MODULE_LABEL: Record<AnalysisModule, string> = {
  structure: "BOS / CHoCH", order_blocks: "Order blocks", liquidity_sweeps: "Liquidity sweeps",
  fvg: "Fair value gaps", equal_levels: "Equal highs/lows", support_resistance: "Support/resistance",
  fibonacci: "Fibonacci", orb: "Opening range", volume: "Volume spikes", swings: "Swing points",
};

const KIND_NAME: Record<string, string> = {
  break_of_structure: "Break of structure", change_of_character: "Change of character",
  fair_value_gap: "Fair value gap", order_block: "Order block", liquidity_sweep: "Liquidity sweep",
  equal_highs: "Equal highs", equal_lows: "Equal lows", support_resistance: "Support/resistance",
  fibonacci_retracement: "Fibonacci retracement", opening_range_breakout: "Opening-range breakout",
  volume_spike: "Volume spike", swing_high: "Swing high", swing_low: "Swing low",
};

const utc = (s: string) => s.slice(0, 16).replace("T", " ");

interface Props {
  conf: AnalysisConf;
  onConf: (c: AnalysisConf) => void;
  data: AnalysisPayload | undefined;
  detections: Detection[];
  asOf: number | null;
  loading: boolean;
  error: string | null;
  selected: string | null;
  onSelect: (id: string | null) => void;
  onClose: () => void;
}

export function AnalysisPanel({ conf, onConf, data, detections, asOf, loading, error, selected, onSelect, onClose }: Props) {
  const list = [...detections].sort((a, b) => b.detected_at.localeCompare(a.detected_at));
  const toggle = (m: AnalysisModule) => onConf({
    ...conf, modules: conf.modules.includes(m) ? conf.modules.filter((x) => x !== m) : [...conf.modules, m],
  });
  return (
    <aside className="analysis-panel" aria-label="Analysis">
      <div className="ap-head">
        <b>Analysis</b>
        <label className="small"><input type="checkbox" checked={conf.enabled}
          onChange={(e) => onConf({ ...conf, enabled: e.target.checked })} /> on</label>
        <button className="secondary sm" onClick={onClose} aria-label="Close analysis">✕</button>
      </div>
      <p className="disclaimer" role="note">
        Pattern detection, not a trading signal. Every item lists what would invalidate it.
      </p>
      <details className="ap-modules">
        <summary className="small">Modules ({conf.modules.length})</summary>
        {ANALYSIS_MODULES.map((m) => (
          <label key={m} className="small"><input type="checkbox" checked={conf.modules.includes(m)}
            onChange={() => toggle(m)} /> {MODULE_LABEL[m]}</label>
        ))}
        <label className="small"><input type="checkbox" checked={conf.show_invalidated}
          onChange={(e) => onConf({ ...conf, show_invalidated: e.target.checked })} /> Show invalidated</label>
        <label className="small">On chart:{" "}
          <select aria-label="Detections drawn per kind" value={conf.max_per_kind ?? 3}
                  onChange={(e) => onConf({ ...conf, max_per_kind: Number(e.target.value) })}>
            {[1, 3, 5, 10, 0].map((n) => <option key={n} value={n}>{n === 0 ? "all" : `latest ${n}`} per kind</option>)}
          </select>
        </label>
      </details>
      {data && <RelatedMarkets symbol={data.symbol} timeframe={data.timeframe} />}
      {asOf !== null && (
        <p className="small warn">
          Replay: only detections known by the shown bar, with their status at that time. Support/resistance
          and Fibonacci are hidden: they are built from the whole window, including later bars.
        </p>
      )}
      {loading && <p className="muted small">Analysing closed bars…</p>}
      {error && <p className="error small" role="alert">Analysis failed: {error}</p>}
      {data?.kind === "unavailable" && <p className="muted small">{data.reason}</p>}
      {data?.kind === "analysis" && (
        <p className="muted small">
          {data.bars_used} closed bars via {data.provenance?.source} · engine {data.engine_version}
          {data.last_closed_bar && ` · last closed ${utc(data.last_closed_bar)} UTC`}
        </p>
      )}
      {conf.enabled && data?.kind === "analysis" && list.length === 0 && (
        <p className="muted small">Nothing detected with the current modules and window.</p>
      )}
      <ol className="ap-list">
        {list.map((d) => {
          const st = statusAt(d, asOf);
          const open = d.id === selected;
          return (
            <li key={d.id} className={`det ${d.direction} ${st} ${open ? "open" : ""}`} data-kind={d.kind}>
              <button className="det-row" onClick={() => onSelect(open ? null : d.id)} aria-expanded={open}>
                <span className={`dir ${d.direction}`}>{d.direction === "bullish" ? "▲" : d.direction === "bearish" ? "▼" : "◆"}</span>
                <span className="det-kind">{shortKind(d.kind)}</span>
                <span className={`status ${st}`}>{st}</span>
                <span className="muted small">{utc(d.detected_at)}</span>
              </button>
              {open && (
                <div className="det-body small">
                  <p><b>{KIND_NAME[d.kind] ?? d.kind}</b> · {d.symbol} · {d.timeframe} · {d.direction}</p>
                  <p>Formed {utc(d.formed_at)} · detected {utc(d.detected_at)} UTC (bar close)</p>
                  <table className="levels"><tbody>
                    {Object.entries(d.levels).map(([k, v]) => (
                      <tr key={k}><td>{k.replaceAll("_", " ")}</td><td>{fmtPrice(v)}</td></tr>
                    ))}
                  </tbody></table>
                  <p>{d.explanation}</p>
                  <p><b>Invalidated if:</b> {d.invalidation}</p>
                  {d.history.filter((h) => asOf === null || Date.parse(h.at) / 1000 <= asOf).map((h) => (
                    <p key={h.at + h.status} className="muted">{utc(h.at)} → {h.status}: {h.note}</p>
                  ))}
                  <p className="muted">Parameters: {Object.entries(d.params).map(([k, v]) => `${k}=${String(v)}`).join(", ")}</p>
                  <p className="muted">{d.disclaimer}</p>
                  <ConfirmationView det={d} />
                  <PlanTrade det={d} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {data?.notes?.map((n) => <p key={n} className="muted small">{n}</p>)}
    </aside>
  );
}

/** Opens the paper ticket prefilled from a detection: direction, and the invalidation level as
 * the stop. Nothing is submitted; the risk engine still checks everything. */
export function planTradeHref(d: Detection): string | null {
  if (d.direction === "neutral" || d.status === "invalidated") return null;
  const qs = new URLSearchParams({
    symbol: d.symbol, side: d.direction === "bullish" ? "buy" : "sell", detection: d.id,
    note: `${shortKind(d.kind)} ${d.timeframe} (${d.direction})`,
  });
  if (d.invalidation_level) qs.set("sl", d.invalidation_level);
  return `/paper?${qs}`;
}

function PlanTrade({ det }: { det: Detection }) {
  const href = planTradeHref(det);
  if (!href) return null;
  return (
    <p className="small">
      <Link to={href} data-testid="plan-trade">Plan a paper trade from this detection →</Link>{" "}
      <span className="muted">prefills side and the invalidation level as stop-loss; you choose the size</span>
    </p>
  );
}
