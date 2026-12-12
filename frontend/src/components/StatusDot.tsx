export function StatusDot({ ok, pending }: { ok: boolean; pending?: boolean }) {
  const cls = pending ? "pending" : ok ? "ok" : "bad";
  return <span className={`status-dot ${cls}`} aria-label={pending ? "checking" : ok ? "healthy" : "unhealthy"} />;
}
