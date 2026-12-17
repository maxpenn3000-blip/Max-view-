import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { AssetClass, Instrument, Meta } from "../api/types";
import { FeedBadge } from "../components/FeedBadge";

export function Markets() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("symbol");
  const meta = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta") });
  const inst = useQuery({ queryKey: ["instruments"], queryFn: () => api<Instrument[]>("/api/instruments") });
  const fromSymbol = inst.data?.find((i) => i.symbol === selected)?.asset_class;
  const active = (params.get("class") as AssetClass | null) ?? fromSymbol ?? "forex";
  const rows = inst.data?.filter((i) => i.asset_class === active) ?? [];

  return (
    <section>
      <h1 className="page-title">Markets</h1>
      <div className="tabs" role="tablist">
        {meta.data?.asset_classes.map((ac) => (
          <button key={ac.id} role="tab" aria-selected={ac.id === active}
                  className={ac.id === active ? "tab active" : "tab"}
                  onClick={() => setParams({ class: ac.id })}>
            {ac.label}
            <span className="count">{inst.data?.filter((i) => i.asset_class === ac.id).length ?? ""}</span>
          </button>
        ))}
      </div>
      <div className="card">
        <table className="table" data-asset-class={active}>
          <thead>
            <tr><th>Symbol</th><th>Name</th><th>Venue</th><th>Sector</th>
              <th>Best free data</th><th>Sources</th><th>Proxies</th><th></th></tr>
          </thead>
          <tbody>
            {rows.map((i) => (
              <tr key={i.symbol} className={i.symbol === selected ? "selected" : ""}>
                <td className="sym">{i.symbol}</td>
                <td>{i.name}{i.note && <div className="small muted">{i.note}</div>}</td>
                <td>{i.exchange ?? "—"}</td>
                <td>{i.sector ?? "—"}</td>
                <td>{i.coverage.best_feed_when_ready
                  ? <FeedBadge feed={i.coverage.best_feed_when_ready} />
                  : <span className="tag warn">Paid feed only</span>}</td>
                <td className="small">{i.coverage.sources.map((s) => (
                  <div key={s.provider} className={`st-${s.status}`}>{s.provider}: {s.provider_symbol}</div>
                ))}{i.coverage.sources.length === 0 && <span className="muted">none</span>}</td>
                <td className="small">{i.proxies.length ? i.proxies.join(", ") : "—"}</td>
                <td><Link className="chart-link" to={`/charts?symbol=${encodeURIComponent(i.symbol)}`}>Chart</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="notice">Prices and charts arrive in Milestone 3. Proxies are different instruments
          that track this market; they are always labelled as proxies.</p>
      </div>
    </section>
  );
}
