import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Instrument, Meta, Provider, SystemStatus } from "../api/types";
import { FeedBadge } from "../components/FeedBadge";
import { StatusDot } from "../components/StatusDot";
import type { StreamInfo } from "../hooks/useEventStream";

const STATUS_TEXT: Record<Provider["status"], string> = {
  ready: "Ready",
  needs_credentials: "Needs free API key",
  not_implemented: "Adapter scheduled",
  disabled_paid: "Paid · not enabled",
};

function SystemPanel({ stream }: { stream: StreamInfo }) {
  const { data: s, isLoading, isError } = useQuery({
    queryKey: ["status"],
    queryFn: () => api<SystemStatus>("/api/system/status"),
    refetchInterval: 5000,
  });
  const ping = useMutation({ mutationFn: () => api<{ ok: boolean; round_trip_ms: number }>(
    "/api/system/worker-ping", { method: "POST" }) });

  const rows: { name: string; ok: boolean; detail: string }[] = s ? [
    { name: "API server", ok: s.api.ok, detail: `v${s.api.version} · up ${Math.round(s.api.uptime_s)}s` },
    { name: "PostgreSQL", ok: s.database.ok,
      detail: s.database.ok ? `${s.database.latency_ms} ms · schema ${s.database.migration} · ${s.database.timescaledb ? "TimescaleDB" : "plain Postgres"}` : s.database.error ?? "down" },
    { name: "Redis", ok: s.redis.ok, detail: s.redis.ok ? `${s.redis.latency_ms} ms` : s.redis.error ?? "down" },
    { name: "Worker", ok: s.worker.ok,
      detail: s.worker.ok ? `heartbeat #${s.worker.seq} · ${s.worker.last_heartbeat_age_s}s ago` : s.worker.error ?? "stale" },
    { name: "WebSocket", ok: stream.state === "live",
      detail: stream.state === "live" ? `live · ${stream.heartbeatSeq != null ? `event #${stream.heartbeatSeq}` : "waiting for events"}` : stream.state },
  ] : [];

  return (
    <div className="card" data-testid="system-panel">
      <div className="card-head">
        <h2>System</h2>
        {s && <span className="tag paper">Execution: {s.execution.mode.toUpperCase()} only</span>}
      </div>
      {isLoading && <p className="muted">Checking components…</p>}
      {isError && <p className="error">API unreachable.</p>}
      <ul className="components">
        {rows.map((r) => (
          <li key={r.name}><StatusDot ok={r.ok} /><span className="cname">{r.name}</span>
            <span className="cdetail">{r.detail}</span></li>
        ))}
      </ul>
      <div className="row">
        <button className="secondary" onClick={() => ping.mutate()} disabled={ping.isPending}>
          Test API ↔ worker round trip
        </button>
        {ping.data && <span className="ok-text" data-testid="ping-result">Worker answered in {ping.data.round_trip_ms} ms</span>}
        {ping.isError && <span className="error">Worker did not answer</span>}
      </div>
    </div>
  );
}

function CoveragePanel() {
  const meta = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta") });
  const inst = useQuery({ queryKey: ["instruments"], queryFn: () => api<Instrument[]>("/api/instruments") });
  if (!meta.data || !inst.data) return <div className="card"><p className="muted">Loading markets…</p></div>;
  return (
    <div className="card wide" data-testid="coverage-panel">
      <div className="card-head">
        <h2>Markets by asset class</h2>
        <span className="muted small">What each market can get on the free tier, once its adapter is built</span>
      </div>
      <div className="ac-grid">
        {meta.data.asset_classes.map((ac) => {
          const rows = inst.data.filter((i) => i.asset_class === ac.id);
          const feeds = rows.map((r) => r.coverage.best_feed_when_ready).filter(Boolean);
          const best = (["realtime", "delayed", "historical"] as const).find((f) => feeds.includes(f));
          const proxyOnly = rows.filter((r) => !r.coverage.best_feed_when_ready).length;
          return (
            <Link key={ac.id} to={`/markets?class=${ac.id}`} className={`ac-tile ac-border-${ac.id}`}>
              <div className="ac-label">{ac.label}</div>
              <div className="ac-count">{rows.length} instruments</div>
              <div className="ac-feed">
                {best ? <FeedBadge feed={best} /> : <span className="tag warn">Paid feed only</span>}
              </div>
              {proxyOnly > 0 && <div className="small muted">{proxyOnly} via proxy until a paid feed is approved</div>}
            </Link>
          );
        })}
      </div>
      <p className="notice">No prices are shown yet: market-data adapters arrive in Milestone 3.
        TraderView never displays invented prices or candles.</p>
    </div>
  );
}

function ProvidersPanel() {
  const { data } = useQuery({ queryKey: ["providers"], queryFn: () => api<Provider[]>("/api/providers") });
  return (
    <div className="card" data-testid="providers-panel">
      <div className="card-head"><h2>Data providers</h2><Link to="/settings" className="small">Configure →</Link></div>
      <table className="table compact">
        <thead><tr><th>Provider</th><th>Cost</th><th>Status</th></tr></thead>
        <tbody>
          {data?.map((p) => (
            <tr key={p.id}>
              <td>{p.name}</td>
              <td><span className={`tag ${p.cost_tier}`}>{p.cost_tier}</span></td>
              <td className={`st-${p.status}`}>{STATUS_TEXT[p.status]}{p.status === "not_implemented" ? ` (${p.implemented_in})` : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LegendPanel() {
  const { data } = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta") });
  return (
    <div className="card" data-testid="legend-panel">
      <div className="card-head"><h2>Data labels</h2></div>
      <ul className="legend">
        {data?.feed_classes.map((f) => (
          <li key={f.id}><FeedBadge feed={f.id} /><span>{f.description}</span></li>
        ))}
      </ul>
      {data && (
        <p className="small muted">Preferred analysis timeframes:{" "}
          {data.preferred_timeframes.map((t) => <span key={t} className="tf-chip">{t}</span>)}
        </p>
      )}
    </div>
  );
}

export function Dashboard({ stream }: { stream: StreamInfo }) {
  return (
    <section>
      <h1 className="page-title">Dashboard</h1>
      <div className="dash-grid">
        <SystemPanel stream={stream} />
        <LegendPanel />
        <CoveragePanel />
        <ProvidersPanel />
      </div>
    </section>
  );
}
