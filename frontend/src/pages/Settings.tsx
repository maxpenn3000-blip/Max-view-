import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Provider } from "../api/types";

export function Settings({ onLogout }: { onLogout: () => void }) {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["providers"], queryFn: () => api<Provider[]>("/api/providers") });

  async function logout() {
    await api("/api/auth/logout", { method: "POST" });
    qc.clear();
    onLogout();
  }

  return (
    <section>
      <h1 className="page-title">Settings</h1>
      <div className="card">
        <div className="card-head"><h2>Market-data credentials</h2></div>
        <p className="small muted">Keys are set as server environment variables (see <code>.env</code>) and never
          leave the backend. This page only shows whether each one is present.</p>
        <table className="table">
          <thead><tr><th>Provider</th><th>Cost</th><th>Environment variables</th><th>Configured</th><th>Terms</th></tr></thead>
          <tbody>
            {data?.map((p) => (
              <tr key={p.id}>
                <td><a href={p.website} target="_blank" rel="noreferrer">{p.name}</a></td>
                <td><span className={`tag ${p.cost_tier}`}>{p.cost_tier}</span></td>
                <td className="small">{p.credential_settings.length ? p.credential_settings.map((c) => <code key={c}>{c}</code>) : "No key needed"}</td>
                <td>{p.credential_settings.length === 0 ? "—" : p.credentials_configured ? "Yes" : "No"}</td>
                <td className="small muted">{p.terms_note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <div className="card-head"><h2>Session</h2></div>
        <button className="secondary" onClick={logout}>Sign out</button>
      </div>
    </section>
  );
}
