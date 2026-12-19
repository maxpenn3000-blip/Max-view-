import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { AssetClass, SnapshotRow, Timeframe } from "../api/types";
import { shortKind } from "../charts/geometry";
import { FeedBadge } from "../components/FeedBadge";
import {
  applyFilters, EMPTY, type Filters, type NumField, PRESETS, recentMatches, type SortKey, sortRows,
} from "../screener/filter";
import { age, useSnapshots } from "./Heatmaps";

const CLASSES: { id: AssetClass; label: string }[] = [
  { id: "forex", label: "Forex" }, { id: "stock", label: "Stocks" }, { id: "etf", label: "ETFs" },
  { id: "future", label: "Futures" }, { id: "commodity", label: "Commodities" },
  { id: "index", label: "Indices" }, { id: "crypto", label: "Crypto" },
];
const SCAN_TFS: Timeframe[] = ["15m", "30m", "4h"];
const DET_KINDS = [
  ["break_of_structure", "BOS"], ["change_of_character", "CHoCH"], ["fair_value_gap", "FVG"],
  ["order_block", "Order block"], ["liquidity_sweep", "Sweep"], ["equal_highs", "Equal highs"],
  ["equal_lows", "Equal lows"], ["opening_range_breakout", "ORB"], ["volume_spike", "Volume spike"],
] as const;
const RANGE_FIELDS: { id: NumField; label: string }[] = [
  { id: "chg_1d", label: "1D %" }, { id: "chg_1w", label: "1W %" }, { id: "chg_1m", label: "1M %" },
  { id: "rsi14", label: "RSI" }, { id: "dist_sma200", label: "vs 200D %" }, { id: "atr_pct", label: "ATR %" },
  { id: "rvol", label: "RVOL" },
];

const fmtNum = (v: number | null | undefined, d = 2, signed = false) =>
  v === null || v === undefined ? <span className="muted">—</span>
    : <span className={signed ? (v > 0 ? "up" : v < 0 ? "down" : "") : ""}>{signed && v > 0 ? "+" : ""}{v.toFixed(d)}</span>;
const fmtLast = (v: number | undefined) =>
  v === undefined ? "—" : v.toLocaleString("en-US", { maximumSignificantDigits: 7 });

export function Screener() {
  const snaps = useSnapshots();
  const [f, setF] = useState<Filters>(EMPTY);
  const [preset, setPreset] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "symbol", desc: false });
  const all = snaps.data?.rows ?? [];
  const rows = useMemo(() => sortRows(applyFilters(all, f), sort.key, sort.desc), [all, f, sort]);
  const upd = (p: Partial<Filters>) => { setF({ ...f, ...p }); setPreset(null); };
  const setRange = (k: NumField, side: "min" | "max", raw: string) => {
    const v = raw === "" ? undefined : Number(raw);
    upd({ ranges: { ...f.ranges, [k]: { ...f.ranges[k], [side]: Number.isFinite(v) ? v : undefined } } });
  };
  const det = f.det ?? { kinds: [], direction: "any" as const, timeframes: [] };
  const th = (key: SortKey, label: string, num = true) => (
    <th className={num ? "num" : ""} aria-sort={sort.key === key ? (sort.desc ? "descending" : "ascending") : "none"}>
      <button onClick={() => setSort({ key, desc: sort.key === key ? !sort.desc : num })}>
        {label}{sort.key === key ? (sort.desc ? " ▼" : " ▲") : ""}
      </button>
    </th>
  );
  const shownDetections = (r: SnapshotRow) => (f.det ? recentMatches(r, f.det) : r.recent ?? []);

  return (
    <section>
      <h1 className="page-title">Screener</h1>
      <div className="presets" role="group" aria-label="Presets">
        {PRESETS.map((p) => (
          <button key={p.id} title={p.help} className={`secondary sm ${preset === p.id ? "active" : ""}`}
                  aria-pressed={preset === p.id}
                  onClick={() => { setF(p.filters); setPreset(p.id); }}>{p.label}</button>
        ))}
        <button className="secondary sm" onClick={() => { setF(EMPTY); setPreset(null); }}>Clear</button>
      </div>
      <details className="card" open>
        <summary className="small">Filters</summary>
        <div className="toolbar">
          <input aria-label="Search symbol" placeholder="Symbol or name" value={f.q} onChange={(e) => upd({ q: e.target.value })} />
          {CLASSES.map((c) => (
            <label key={c.id}><input type="checkbox" checked={f.classes.includes(c.id)}
              onChange={() => upd({ classes: f.classes.includes(c.id) ? f.classes.filter((x) => x !== c.id) : [...f.classes, c.id] })} /> {c.label}</label>
          ))}
          <label><input type="checkbox" checked={f.withDataOnly} onChange={(e) => upd({ withDataOnly: e.target.checked })} /> Only with data</label>
        </div>
        <div className="toolbar">
          {RANGE_FIELDS.map((r) => (
            <label key={r.id}>{r.label}{" "}
              <input type="number" step="any" style={{ width: 64 }} aria-label={`${r.label} min`} placeholder="min"
                     value={f.ranges[r.id]?.min ?? ""} onChange={(e) => setRange(r.id, "min", e.target.value)} />
              <input type="number" step="any" style={{ width: 64 }} aria-label={`${r.label} max`} placeholder="max"
                     value={f.ranges[r.id]?.max ?? ""} onChange={(e) => setRange(r.id, "max", e.target.value)} />
            </label>
          ))}
          <label><input type="checkbox" checked={f.newHigh} onChange={(e) => upd({ newHigh: e.target.checked })} /> New 20D high</label>
          <label><input type="checkbox" checked={f.newLow} onChange={(e) => upd({ newLow: e.target.checked })} /> New 20D low</label>
        </div>
        <div className="toolbar">
          <label><input type="checkbox" checked={f.det !== null}
            onChange={(e) => upd({ det: e.target.checked ? det : null })} /> Recent detection (last 3 closed bars)</label>
          {f.det && <>
            {DET_KINDS.map(([k, label]) => (
              <label key={k}><input type="checkbox" checked={det.kinds.includes(k)}
                onChange={() => upd({ det: { ...det, kinds: det.kinds.includes(k) ? det.kinds.filter((x) => x !== k) : [...det.kinds, k] } })} /> {label}</label>
            ))}
            <select aria-label="Detection direction" value={det.direction}
                    onChange={(e) => upd({ det: { ...det, direction: e.target.value as typeof det.direction } })}>
              <option value="any">any direction</option><option value="bullish">bullish</option><option value="bearish">bearish</option>
            </select>
            {SCAN_TFS.map((tf) => (
              <label key={tf}><input type="checkbox" checked={det.timeframes.includes(tf)}
                onChange={() => upd({ det: { ...det, timeframes: det.timeframes.includes(tf) ? det.timeframes.filter((x) => x !== tf) : [...det.timeframes, tf] } })} /> {tf}</label>
            ))}
          </>}
        </div>
        <p className="muted small">A range filter excludes instruments with no value for that field. Detection
          filters use the worker's latest scan of 15m, 30m and 4h (closed bars only).</p>
      </details>
      {snaps.isError && <p className="error" role="alert">Could not load snapshots: {String(snaps.error)}</p>}
      <p className="muted small" data-testid="screener-count">
        {rows.length} of {all.length} instruments
        {snaps.data?.meta ? ` · last scan ${age(snaps.data.meta.finished_at)}` : " · no scan has finished yet"}
      </p>
      <div className="card" style={{ overflowX: "auto" }}>
        <table className="table scr-table">
          <thead><tr>
            {th("symbol", "Symbol", false)}{th("asset_class", "Class", false)}{th("last", "Last")}
            {th("chg_1d", "1D %")}{th("chg_1w", "1W %")}{th("chg_1m", "1M %")}{th("rsi14", "RSI")}
            {th("dist_sma200", "vs 200D")}{th("atr_pct", "ATR %")}{th("rvol", "RVOL")}
            <th>20D</th><th>Recent detections</th><th>Feed</th>
          </tr></thead>
          <tbody>
            {rows.map((r) => {
              const m = r.status === "ok" ? r.metrics : undefined;
              const dets = shownDetections(r);
              return (
                <tr key={r.symbol} data-symbol={r.symbol}>
                  <td className="sym"><Link to={`/charts?symbol=${encodeURIComponent(r.symbol)}`}>{r.symbol}</Link></td>
                  <td className="small">{r.asset_class}</td>
                  {m ? <>
                    <td className="num">{fmtLast(m.last)}</td>
                    <td className="num">{fmtNum(m.chg_1d, 2, true)}</td><td className="num">{fmtNum(m.chg_1w, 2, true)}</td>
                    <td className="num">{fmtNum(m.chg_1m, 2, true)}</td><td className="num">{fmtNum(m.rsi14, 1)}</td>
                    <td className="num">{fmtNum(m.dist_sma200, 1, true)}</td><td className="num">{fmtNum(m.atr_pct)}</td>
                    <td className="num">{fmtNum(m.rvol)}</td>
                    <td className="small">{m.new_high_20d ? "new high" : m.new_low_20d ? "new low" : ""}</td>
                  </> : <td colSpan={9} className="muted small">{r.reason ?? r.status}</td>}
                  <td>{dets.map((d) => (
                    <span key={d.id} className={`det-chip ${d.direction}`} title={`${d.kind} · ${d.status} · detected ${d.detected_at.slice(0, 16).replace("T", " ")} UTC`}>
                      {d.direction === "bullish" ? "▲" : d.direction === "bearish" ? "▼" : "◆"} {shortKind(d.kind)} {d.timeframe}
                    </span>
                  ))}</td>
                  <td>{r.provenance && <FeedBadge feed={r.provenance.feed_class} delaySeconds={r.provenance.delay_seconds} />}
                    {r.computed_at && <div className="muted small">{age(r.computed_at)}</div>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="notice">Detections are pattern matches, not trading signals; open the chart to see each
        one's levels and invalidation conditions.</p>
    </section>
  );
}
