import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Grid, LayoutConfig, PaneConfig, PriceAlert, SavedLayout } from "../api/types";
import { ChartPane } from "../charts/ChartPane";
import { applyGrid, DEFAULT_LAYOUT, fmtPrice, GRID_PANES } from "../charts/data";
import { CrosshairSync } from "../charts/sync";

const GRIDS = Object.keys(GRID_PANES) as Grid[];

export function Charts() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [cfg, setCfg] = useState<LayoutConfig>(DEFAULT_LAYOUT);
  const [current, setCurrent] = useState<SavedLayout | null>(null);
  const [dirty, setDirty] = useState(false);
  const [showAlerts, setShowAlerts] = useState(false);
  const sync = useMemo(() => new CrosshairSync(), []);

  const layouts = useQuery({ queryKey: ["layouts"], queryFn: () => api<SavedLayout[]>("/api/layouts") });

  // Open the default saved layout once; a ?symbol= link (from Markets) overrides pane 1.
  const [booted, setBooted] = useState(false);
  useEffect(() => {
    if (booted || !layouts.data) return;
    const def = layouts.data.find((l) => l.is_default);
    let next = def ? def.config : DEFAULT_LAYOUT;
    if (def) setCurrent(def);
    const sym = params.get("symbol");
    if (sym) {
      next = { ...next, panes: next.panes.map((p, i) => (i === 0 ? { ...p, symbol: sym, drawings: [] } : p)) };
      setDirty(Boolean(def));
      params.delete("symbol");
      setParams(params, { replace: true });
    }
    setCfg(next);
    setBooted(true);
  }, [booted, layouts.data, params, setParams]);

  const update = (next: LayoutConfig) => {
    setCfg(next);
    setDirty(true);
  };
  const setPane = (i: number, p: PaneConfig) => {
    const tfChanged = p.timeframe !== cfg.panes[i]?.timeframe;
    update({
      ...cfg,
      panes: cfg.panes.map((x, j) => {
        if (j === i) return p;
        return cfg.sync_timeframe && tfChanged ? { ...x, timeframe: p.timeframe } : x;
      }),
    });
  };

  const save = useMutation({
    mutationFn: async (asNew: boolean) => {
      if (current && !asNew) {
        return api<SavedLayout>(`/api/layouts/${current.id}`, {
          method: "PUT", body: JSON.stringify({ name: current.name, config: cfg, is_default: current.is_default }),
        });
      }
      const name = window.prompt("Layout name", current ? `${current.name} copy` : "My layout");
      if (!name) return null;
      return api<SavedLayout>("/api/layouts", {
        method: "POST", body: JSON.stringify({ name, config: cfg, is_default: !layouts.data?.length }),
      });
    },
    onSuccess: (saved) => {
      if (!saved) return;
      setCurrent(saved);
      setDirty(false);
      qc.invalidateQueries({ queryKey: ["layouts"] });
    },
  });

  const open = (id: string) => {
    const l = layouts.data?.find((x) => x.id === id);
    if (!l) return;
    setCurrent(l);
    setCfg(l.config);
    setDirty(false);
  };

  return (
    <div className="charts-page">
      <div className="charts-toolbar">
        <div className="grid-picker" role="group" aria-label="Layout grid">
          {GRIDS.map((g) => (
            <button key={g} className={`tf ${g === cfg.grid ? "on" : ""}`} aria-pressed={g === cfg.grid}
                    title={`${GRID_PANES[g]} pane(s)`} onClick={() => update(applyGrid(cfg, g))}>
              <GridIcon grid={g} />
            </button>
          ))}
        </div>
        <label className="check">
          <input type="checkbox" checked={cfg.sync_crosshair}
                 onChange={(e) => update({ ...cfg, sync_crosshair: e.target.checked })} />
          Sync crosshair
        </label>
        <label className="check">
          <input type="checkbox" checked={cfg.sync_timeframe}
                 onChange={(e) => update({ ...cfg, sync_timeframe: e.target.checked })} />
          Sync timeframe
        </label>
        <div className="spacer" />
        <select aria-label="Saved layouts" value={current?.id ?? ""} onChange={(e) => open(e.target.value)}>
          <option value="" disabled>{layouts.data?.length ? "Open layout…" : "No saved layouts"}</option>
          {layouts.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.name}{l.is_default ? " (default)" : ""}</option>
          ))}
        </select>
        <button className="secondary sm" disabled={save.isPending || (!dirty && !!current)}
                onClick={() => save.mutate(false)}>
          {current ? (dirty ? "Save" : "Saved") : "Save layout"}
        </button>
        {current && <button className="secondary sm" onClick={() => save.mutate(true)}>Save as…</button>}
        <button className={`secondary sm ${showAlerts ? "on" : ""}`} onClick={() => setShowAlerts((v) => !v)}>
          Alerts
        </button>
      </div>
      {save.error && <p className="error small">Could not save: {(save.error as Error).message}</p>}

      <div className="charts-main">
        <div className={`pane-grid grid-${cfg.grid}`}>
          {cfg.panes.map((p, i) => (
            <ChartPane key={i} index={i} pane={p} onChange={(np) => setPane(i, np)}
                       sync={sync} syncEnabled={cfg.sync_crosshair} />
          ))}
        </div>
        {showAlerts && <AlertsPanel />}
      </div>
    </div>
  );
}

function AlertsPanel() {
  const qc = useQueryClient();
  const alerts = useQuery({ queryKey: ["alerts", "all"], queryFn: () => api<PriceAlert[]>("/api/alerts") });
  const cancel = useMutation({
    mutationFn: (id: number) => api<void>(`/api/alerts/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
  });
  const rows = alerts.data ?? [];
  return (
    <aside className="alerts-panel" aria-label="Price alerts">
      <h3>Price alerts</h3>
      <p className="muted small">Checked by the server against real quotes for as long as it runs, even with this page closed.</p>
      {rows.length === 0 && <p className="muted">No alerts yet. Use “Alert” on a chart.</p>}
      <ul>
        {rows.map((a) => (
          <li key={a.id} className={`alert-row ${a.status}`}>
            <div>
              <b>{a.symbol}</b> {a.direction === "above" ? "↑ above" : "↓ below"} {fmtPrice(a.price)}
            </div>
            <div className="muted small">
              {a.status === "triggered"
                ? `triggered ${new Date(a.triggered_at!).toLocaleString()} at ${fmtPrice(a.trigger_price)} via ${a.trigger_source}`
                : a.status}
            </div>
            {a.status === "active" && (
              <button className="secondary sm" onClick={() => cancel.mutate(a.id)}>Cancel</button>
            )}
          </li>
        ))}
      </ul>
    </aside>
  );
}

function GridIcon({ grid }: { grid: Grid }) {
  const [rows, cols] = grid === "2x2" ? [2, 2] : grid === "1x2" ? [1, 2] : grid === "2x1" ? [2, 1]
    : grid === "1x3" ? [1, 3] : grid === "3x1" ? [3, 1] : [1, 1];
  const cells = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      cells.push(<rect key={`${r}${c}`} x={1 + (c * 16) / cols} y={1 + (r * 12) / rows}
                       width={16 / cols - 1.5} height={12 / rows - 1.5} rx="1" />);
    }
  }
  return <svg width="18" height="14" viewBox="0 0 18 14" fill="currentColor" aria-label={grid}>{cells}</svg>;
}
