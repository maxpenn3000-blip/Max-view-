import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api/client";

export function Login({ onSuccess }: { onSuccess: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/auth/login", { method: "POST", body: JSON.stringify({ password }) });
      onSuccess();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429
        ? "Too many attempts. Wait a minute and try again."
        : "Incorrect password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <form className="login card" onSubmit={submit}>
        <h1>TraderView</h1>
        <p className="muted">Personal trading terminal · analysis and paper trading only</p>
        <label htmlFor="pw">Owner password</label>
        <input id="pw" type="password" autoComplete="current-password" value={password}
               onChange={(e) => setPassword(e.target.value)} autoFocus />
        {error && <p className="error" role="alert">{error}</p>}
        <button type="submit" disabled={busy || !password}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}
