import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { GroupStats, JournalEntry, JournalPayload, PaperPosition, PaperStats } from "../api/types";
import { fmtPrice } from "../charts/data";
import { money, num, signClass, usePaperEvents } from "../paper/usePaper";

const MAX_IMAGE = 5 * 1024 * 1024;

interface Draft { title: string; body: string; setup: string; tags: string; rating: number | null }
const toDraft = (e: JournalEntry | null): Draft => ({
  title: e?.title ?? "", body: e?.body ?? "", setup: e?.setup ?? "", tags: (e?.tags ?? []).join(", "),
  rating: e?.rating ?? null,
});
const payload = (d: Draft) => ({
  title: d.title, body: d.body, setup: d.setup.trim() || null, rating: d.rating,
  tags: d.tags.split(",").map((t) => t.trim()).filter(Boolean),
});

async function uploadImage(entryId: number, file: Blob): Promise<void> {
  if (file.size > MAX_IMAGE) throw new Error("Screenshots are limited to 5 MB");
  const res = await fetch(`/api/journal/entries/${entryId}/images`, {
    method: "POST", credentials: "same-origin", body: file,
    headers: { "Content-Type": file.type || "application/octet-stream" },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : res.statusText);
  }
}

function EntryEditor({ entry, position, onSaved }: {
  entry: JournalEntry | null; position: PaperPosition | null; onSaved: () => void;
}) {
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(toDraft(entry));
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (): Promise<JournalEntry> => {
      if (position) {
        return api<JournalEntry>(`/api/journal/trade-notes/${position.id}`, { method: "PUT", body: JSON.stringify(payload(d)) });
      }
      const id = entry?.id ?? createdId.current;
      if (id !== null) return api<JournalEntry>(`/api/journal/entries/${id}`, { method: "PUT", body: JSON.stringify(payload(d)) });
      return api<JournalEntry>("/api/journal/notes", { method: "POST", body: JSON.stringify(payload(d)) });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["journal"] }); onSaved(); },
  });
  const createdId = useRef<number | null>(entry?.id ?? null);
  const ensureEntry = async (): Promise<number> => {
    if (createdId.current === null) createdId.current = (await save.mutateAsync()).id;
    return createdId.current;
  };
  const addFiles = async (files: Blob[]) => {
    setErr(null);
    try {
      const id = await ensureEntry();
      for (const f of files) await uploadImage(id, f);
      qc.invalidateQueries({ queryKey: ["journal"] });
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };
  const removeImage = useMutation({
    mutationFn: (id: string) => api(`/api/journal/images/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["journal"] }),
  });
  return (
    <form className="journal-editor" aria-label="Journal entry"
          onSubmit={(e) => { e.preventDefault(); save.mutate(); }}
          onPaste={(e) => {
            const imgs = [...e.clipboardData.files].filter((f) => f.type.startsWith("image/"));
            if (imgs.length) { e.preventDefault(); void addFiles(imgs); }
          }}>
      <div className="ticket-grid">
        <label className="field"><span>Title</span>
          <input aria-label="Entry title" maxLength={200} value={d.title} onChange={(e) => setD({ ...d, title: e.target.value })} /></label>
        <label className="field"><span>Setup</span>
          <input aria-label="Setup" maxLength={100} placeholder="e.g. 4h BOS retest" value={d.setup}
                 onChange={(e) => setD({ ...d, setup: e.target.value })} /></label>
        <label className="field"><span>Tags (comma-separated)</span>
          <input aria-label="Tags" value={d.tags} placeholder="fomo, a-setup" onChange={(e) => setD({ ...d, tags: e.target.value })} /></label>
        <div className="field"><span>Execution rating</span>
          <div className="seg" role="group" aria-label="Rating">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" className={d.rating === n ? "on" : ""} aria-pressed={d.rating === n}
                      onClick={() => setD({ ...d, rating: d.rating === n ? null : n })}>{n}</button>
            ))}
          </div></div>
      </div>
      <label className="field"><span>Notes (plan, execution, what to repeat or avoid)</span>
        <textarea aria-label="Entry notes" rows={5} maxLength={20000} value={d.body}
                  onChange={(e) => setD({ ...d, body: e.target.value })} /></label>
      <div className="shots">
        {entry?.images.map((im) => (
          <figure key={im.id} className="shot">
            <a href={im.url} target="_blank" rel="noopener noreferrer"><img src={im.url} alt={im.caption ?? "Screenshot"} /></a>
            <button type="button" className="secondary sm" aria-label="Remove screenshot" onClick={() => removeImage.mutate(im.id)}>×</button>
          </figure>
        ))}
        <label className="shot add" title="PNG, JPEG or WebP up to 5 MB; you can also paste an image">
          + Screenshot
          <input type="file" accept="image/png,image/jpeg,image/webp" aria-label="Add screenshot" multiple hidden
                 onChange={(e) => { const fs = [...(e.target.files ?? [])]; e.target.value = ""; void addFiles(fs); }} />
        </label>
      </div>
      {err && <p className="error small" role="alert">{err}</p>}
      {save.error && <p className="error small" role="alert">{(save.error as Error).message}</p>}
      <button disabled={save.isPending}>{save.isPending ? "Saving…" : "Save entry"}</button>
    </form>
  );
}

function TradeRow({ position: p, entry }: { position: PaperPosition; entry: JournalEntry | null }) {
  const [open, setOpen] = useState(false);
  const net = p.status === "closed" ? p.net_pnl : null;
  return (
    <>
      <tr data-trade={p.symbol} className={open ? "open" : ""}>
        <td className="small muted">{new Date(p.opened_at).toLocaleString()}</td>
        <td><Link to={`/charts?symbol=${encodeURIComponent(p.symbol)}`}>{p.symbol}</Link></td>
        <td><span className={`side ${p.side}`}>{p.side}</span></td>
        <td className="num">{num(p.initial_qty)}</td>
        <td className="num">{fmtPrice(p.entry_price)}</td>
        <td className="num">{p.avg_exit ? fmtPrice(p.avg_exit) : <span className="tag">open</span>}</td>
        <td className={`num ${signClass(net)}`}>{net !== null ? money(net, true) : "—"}</td>
        <td className={`num ${signClass(p.r_multiple)}`}>{p.status === "closed" && p.r_multiple ? `${num(p.r_multiple, 2)}R` : "—"}</td>
        <td>{entry ? <><b>{entry.title || "(untitled)"}</b> {entry.tags.map((t) => <span key={t} className="tag">{t}</span>)}
          {entry.images.length > 0 && <span className="muted small"> · {entry.images.length} 📷</span>}</>
          : <span className="muted small">no notes</span>}</td>
        <td><button className="secondary sm" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Close" : entry ? "Open" : "Write"}</button></td>
      </tr>
      {open && (
        <tr className="row-editor"><td colSpan={10}>
          {p.note && <p className="small muted">Reason at entry: {p.note}</p>}
          {p.detection_id && <p className="small muted">From detection <code>{p.detection_id}</code></p>}
          <EntryEditor entry={entry} position={p} onSaved={() => undefined} />
        </td></tr>
      )}
    </>
  );
}

const STAT_ROWS: [keyof PaperStats, string, (v: unknown) => string][] = [
  ["trades", "Closed trades", (v) => String(v)],
  ["win_rate", "Win rate", (v) => (v == null ? "n/a" : `${num(v as string, 1)}%`)],
  ["net_pnl", "Net P&L", (v) => money(v as string, true)],
  ["expectancy", "Expectancy / trade", (v) => (v == null ? "n/a" : money(v as string, true))],
  ["profit_factor", "Profit factor", (v) => (v == null ? "n/a" : num(v as string, 2))],
  ["avg_r", "Average R", (v) => (v == null ? "n/a" : `${num(v as string, 2)}R`)],
  ["max_drawdown", "Max drawdown", (v) => money(v as string)],
  ["longest_losing_streak", "Longest losing streak", (v) => String(v)],
];

export function Journal() {
  usePaperEvents();
  const [params, setParams] = useSearchParams();
  const filters = { outcome: params.get("outcome") ?? "", tag: params.get("tag") ?? "", symbol: params.get("symbol") ?? "", q: params.get("q") ?? "" };
  const group = params.get("group") ?? "tag";
  const set = (k: string, v: string) => { if (v) params.set(k, v); else params.delete(k); setParams(params, { replace: true }); };
  const [newNote, setNewNote] = useState(false);
  const list = useQuery({
    queryKey: ["journal", "list", filters],
    queryFn: () => api<JournalPayload>(`/api/journal?${new URLSearchParams(Object.entries(filters).filter(([, v]) => v))}`),
  });
  const stats = useQuery({ queryKey: ["paper", "stats"], queryFn: () => api<PaperStats>("/api/paper/stats") });
  const groups = useQuery({ queryKey: ["journal", "groups", group], queryFn: () => api<GroupStats[]>(`/api/journal/stats?group=${group}`) });
  const tags = useQuery({ queryKey: ["journal", "tags"], queryFn: () => api<{ tag: string; count: number }[]>("/api/journal/tags") });

  return (
    <section>
      <h1 className="page-title">Trade Journal</h1>
      {stats.data && (
        <div className="tiles" data-testid="journal-stats">
          {STAT_ROWS.map(([k, label, f]) => (
            <div key={k} className="tile"><div className="tile-label">{label}</div>
              <div className={`tile-value ${k === "net_pnl" || k === "expectancy" ? signClass(stats.data[k] as string) : ""}`}>{f(stats.data[k])}</div></div>
          ))}
        </div>
      )}
      <div className="card">
        <div className="card-head"><h2>Performance by</h2>
          <div className="seg" role="group" aria-label="Group statistics by">
            {["tag", "setup", "symbol", "side"].map((g) => (
              <button key={g} className={group === g ? "on" : ""} aria-pressed={group === g} onClick={() => set("group", g)}>{g}</button>
            ))}
          </div></div>
        {!groups.data?.length ? <p className="muted">Statistics appear once trades are closed.</p> : (
          <table className="table" aria-label="Grouped statistics">
            <thead><tr><th>{group}</th><th className="num">Trades</th><th className="num">Win rate</th><th className="num">Net P&L</th>
              <th className="num">Expectancy</th><th className="num">Profit factor</th><th className="num">Avg R</th></tr></thead>
            <tbody>{groups.data.map((g) => (
              <tr key={g.group}><td>{g.group}</td><td className="num">{g.trades}</td>
                <td className="num">{g.win_rate == null ? "n/a" : `${num(g.win_rate, 1)}%`}</td>
                <td className={`num ${signClass(g.net_pnl)}`}>{money(g.net_pnl, true)}</td>
                <td className="num">{g.expectancy == null ? "n/a" : money(g.expectancy, true)}</td>
                <td className="num">{g.profit_factor == null ? "n/a" : num(g.profit_factor, 2)}</td>
                <td className="num">{g.avg_r == null ? "n/a" : `${num(g.avg_r, 2)}R`}</td></tr>
            ))}</tbody>
          </table>
        )}
        <p className="small muted">Small samples say little: a handful of trades cannot establish an edge.</p>
      </div>
      <div className="toolbar">
        <select aria-label="Outcome" value={filters.outcome} onChange={(e) => set("outcome", e.target.value)}>
          <option value="">All trades</option><option value="win">Winners</option><option value="loss">Losers</option><option value="open">Open</option>
        </select>
        <select aria-label="Tag" value={filters.tag} onChange={(e) => set("tag", e.target.value)}>
          <option value="">Any tag</option>
          {tags.data?.map((t) => <option key={t.tag} value={t.tag}>{t.tag} ({t.count})</option>)}
        </select>
        <input aria-label="Journal symbol" placeholder="Symbol" defaultValue={filters.symbol}
               onKeyDown={(e) => { if (e.key === "Enter") set("symbol", (e.target as HTMLInputElement).value.trim().toUpperCase()); }} />
        <input aria-label="Search notes" placeholder="Search notes" defaultValue={filters.q}
               onKeyDown={(e) => { if (e.key === "Enter") set("q", (e.target as HTMLInputElement).value.trim()); }} />
        <button className="secondary sm" onClick={() => setNewNote(!newNote)}>{newNote ? "Cancel note" : "New note"}</button>
      </div>
      {newNote && <div className="card"><div className="card-head"><h2>New note</h2></div>
        <EntryEditor entry={null} position={null} onSaved={() => setNewNote(false)} /></div>}
      <div className="card">
        <div className="card-head"><h2>Trades</h2><span className="muted small">every paper trade appears here; notes are optional</span></div>
        {list.isLoading ? <p className="muted">Loading…</p> : !list.data?.trades.length ? <p className="muted">No trades match.</p> : (
          <table className="table" aria-label="Journal trades">
            <thead><tr><th>Opened</th><th>Symbol</th><th>Side</th><th className="num">Qty</th><th className="num">Entry</th>
              <th className="num">Exit</th><th className="num">Net</th><th className="num">R</th><th>Notes</th><th /></tr></thead>
            <tbody>{list.data.trades.map((t) => <TradeRow key={t.position.id} position={t.position} entry={t.entry} />)}</tbody>
          </table>
        )}
      </div>
      {!!list.data?.notes.length && (
        <div className="card"><div className="card-head"><h2>Notes</h2></div>
          {list.data.notes.map((n) => <NoteItem key={n.id} entry={n} />)}</div>
      )}
    </section>
  );
}

function NoteItem({ entry }: { entry: JournalEntry }) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const del = useMutation({
    mutationFn: () => api(`/api/journal/entries/${entry.id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["journal"] }),
  });
  return (
    <div className="note-item">
      <div className="card-head"><b>{entry.title || "(untitled)"}</b>
        <span className="muted small">{new Date(entry.created_at).toLocaleString()}</span>
        {entry.tags.map((t) => <span key={t} className="tag">{t}</span>)}
        <span className="row-actions">
          <button className="secondary sm" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit"}</button>
          <button className="secondary sm" onClick={() => del.mutate()}>Delete</button>
        </span></div>
      {open ? <EntryEditor entry={entry} position={null} onSaved={() => setOpen(false)} />
        : entry.body && <p className="note-body">{entry.body}</p>}
    </div>
  );
}
