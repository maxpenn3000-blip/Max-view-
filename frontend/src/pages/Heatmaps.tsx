import { useMutation, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { SnapshotRow, SnapshotsPayload } from "../api/types";
import { FeedBadge } from "../components/FeedBadge";
import {
  colorFor, type ColorMetric, groupKey, type GroupBy, legendStops, METRICS, metricDef, NO_DATA,
  type SizeBy, weights,
} from "../heatmap/metrics";
import { squarify } from "../heatmap/treemap";

// Layout in a nominal 1600x900 box; tiles are positioned in % so the map scales with its container.
const W = 1600, H = 900, HEADER = 22;

export function useSnapshots() {
  return useQuery({
    queryKey: ["snapshots"], queryFn: () => api<SnapshotsPayload>("/api/snapshots"),
    refetchInterval: 60_000,
  });
}

export const age = (iso: string | undefined, now = Date.now()) => {
  if (!iso) return "—";
  const s = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (s < 90) return `${Math.round(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  if (s < 129600) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
};

export function Heatmaps() {
  const [params, setParams] = useSearchParams();
  const color = (params.get("color") as ColorMetric | null) ?? "chg_1d";
  const groupBy = (params.get("group") as GroupBy | null) ?? "asset_class";
  const sizeBy = (params.get("size") as SizeBy | null) ?? "equal";
  const set = (k: string, v: string) => { params.set(k, v); setParams(params, { replace: true }); };
  const navigate = useNavigate();
  const snaps = useSnapshots();
  const refresh = useMutation({ mutationFn: () => api("/api/snapshots/refresh", { method: "POST" }) });
  const def = metricDef(color) ?? metricDef("chg_1d");

  const layout = useMemo(() => {
    const rows = snaps.data?.rows ?? [];
    const groups = new Map<string, SnapshotRow[]>();
    rows.forEach((r) => {
      const k = groupKey(r, groupBy);
      groups.set(k, [...(groups.get(k) ?? []), r]);
    });
    const wts = weights(rows, sizeBy);
    const gw = [...groups.entries()].map(([name, rs]) => ({
      name, rows: rs, w: rs.reduce((a, r) => a + wts.get(r.symbol)!.w, 0),
    }));
    return squarify(gw, (g) => g.w, { x: 0, y: 0, w: W, h: H }).map((g) => ({
      ...g,
      tiles: squarify(g.item.rows, (r) => wts.get(r.symbol)!.w,
        { x: g.x + 2, y: g.y + HEADER, w: g.w - 4, h: g.h - HEADER - 2 })
        .map((t) => ({ ...t, estimated: wts.get(t.item.symbol)!.estimated })),
    }));
  }, [snaps.data, groupBy, sizeBy]);

  const rows = snaps.data?.rows ?? [];
  const withValue = rows.filter((r) => r.status === "ok" && r.metrics && def.get(r.metrics) != null).length;
  const meta = snaps.data?.meta;
  const pctX = (v: number) => `${(v / W) * 100}%`;
  const pctY = (v: number) => `${(v / H) * 100}%`;

  return (
    <section>
      <h1 className="page-title">Heatmaps</h1>
      <div className="toolbar hm-controls">
        <label>Colour{" "}
          <select aria-label="Colour metric" value={def.id} onChange={(e) => set("color", e.target.value)}>
            {METRICS.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
        </label>
        <label>Group{" "}
          <select aria-label="Group by" value={groupBy} onChange={(e) => set("group", e.target.value)}>
            <option value="asset_class">Asset class</option><option value="sector">Sector</option>
          </select>
        </label>
        <label>Size{" "}
          <select aria-label="Size by" value={sizeBy} onChange={(e) => set("size", e.target.value)}>
            <option value="equal">Equal</option><option value="dollar_volume">$ volume (20D, √)</option>
          </select>
        </label>
        <button className="secondary sm" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
          {refresh.isSuccess ? "Scan requested" : "Rescan now"}
        </button>
        <span className="muted small" data-testid="scan-meta">
          {meta ? `Last scan ${age(meta.finished_at)} · ${meta.ok}/${meta.scanned} ok · ${meta.duration_s}s`
            : "No scan has finished yet (the worker scans every 5 minutes)."}
          {" · "}{withValue} of {rows.length} instruments have a value for {def.label}
        </span>
      </div>
      <div className="hm-legend small" aria-label={`Legend for ${def.label}`}>
        <span>{def.kind === "diverging" ? def.fmt(def.center - def.span) : def.fmt(def.center)}</span>
        <span className="hm-ramp" style={{ background: `linear-gradient(90deg, ${legendStops(def).join(",")})` }} />
        <span>{def.fmt(def.center + def.span)}{def.kind === "diverging" ? "" : "+"}</span>
        {def.kind === "diverging" && <span className="muted">grey = {def.fmt(def.center)}</span>}
        <span className="hm-swatch" style={{ background: NO_DATA }} /> <span className="muted">no data</span>
        <span className="muted">· {def.help}</span>
      </div>
      {snaps.isError && <p className="error" role="alert">Could not load snapshots: {String(snaps.error)}</p>}
      <div className="heatmap" role="list" aria-label="Market heatmap">
        {layout.map((g) => (
          <div key={g.item.name} className="hm-group" role="group" aria-label={g.item.name}
               style={{ left: pctX(g.x), top: pctY(g.y), width: pctX(g.w), height: pctY(g.h) }}>
            <span className="hm-group-name">{g.item.name}</span>
          </div>
        ))}
        {layout.flatMap((g) => g.tiles).map((t) => {
          const r = t.item;
          const v = r.status === "ok" && r.metrics ? def.get(r.metrics) : null;
          const ok = v !== null && v !== undefined;
          const why = r.status !== "ok" ? (r.reason ?? r.status)
            : ok ? "" : `${def.label} not available (${r.kind === "line" ? "close-only series" : "not enough data"})`;
          const small = t.w < 90 || t.h < 48;
          const title = [
            `${r.symbol} · ${r.name}`, ok ? `${def.label}: ${def.fmt(v)}` : why,
            r.metrics?.last !== undefined ? `Last ${r.metrics.last} (${r.metrics.last_time?.slice(0, 10)}${r.metrics.last_bar_complete ? "" : ", forming"})` : "",
            r.provenance ? `${r.provenance.source} · ${r.provenance.feed_class}` : "",
            t.estimated && sizeBy === "dollar_volume" ? "No volume: sized at the median" : "",
            r.proxies.length ? `Proxies: ${r.proxies.join(", ")}` : "",
          ].filter(Boolean).join("\n");
          return (
            <button key={r.symbol} role="listitem" className={`hm-tile ${ok ? "" : "nodata"}`}
                    data-symbol={r.symbol} data-status={r.status} title={title}
                    style={{ left: pctX(t.x), top: pctY(t.y), width: pctX(t.w), height: pctY(t.h),
                             background: colorFor(v, def) }}
                    onClick={() => navigate(`/charts?symbol=${encodeURIComponent(r.symbol)}`)}>
              <span className="hm-sym">{r.symbol}</span>
              {!small && <span className="hm-val">{ok ? def.fmt(v) : r.status === "ok" ? "n/a" : r.status.replace("_", " ")}</span>}
              {!small && r.provenance && <span className="hm-feed">{r.provenance.feed_class}</span>}
            </button>
          );
        })}
      </div>
      <p className="notice">
        Values come only from stored daily bars of connected sources; nothing is estimated. Grey-black
        tiles have no value and say why on hover. Click a tile to open its chart. Feed classes:{" "}
        <FeedBadge feed="realtime" /> <FeedBadge feed="delayed" /> <FeedBadge feed="historical" />.
      </p>
    </section>
  );
}
