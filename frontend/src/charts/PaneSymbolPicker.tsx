import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { Instrument } from "../api/types";

/** Symbol switcher for one pane; searches every asset class equally. */
export function PaneSymbolPicker({ symbol, onPick }: { symbol: string; onPick: (s: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [q, setQ] = useState("");
  const term = q.trim();
  const { data } = useQuery({
    queryKey: ["search", term],
    queryFn: () => api<Instrument[]>(`/api/instruments?q=${encodeURIComponent(term)}`),
    enabled: editing && term.length >= 1,
    staleTime: 60_000,
  });
  if (!editing) {
    return (
      <button className="pane-symbol" title="Change symbol" onClick={() => { setQ(""); setEditing(true); }}>
        {symbol}
      </button>
    );
  }
  return (
    <div className="pane-picker">
      <input autoFocus aria-label="Pane symbol" placeholder="Symbol…" value={q}
             onChange={(e) => setQ(e.target.value)}
             onKeyDown={(e) => {
               if (e.key === "Escape") setEditing(false);
               if (e.key === "Enter" && data?.[0]) { onPick(data[0].symbol); setEditing(false); }
             }}
             onBlur={() => setTimeout(() => setEditing(false), 150)} />
      {term && data && (
        <ul className="search-results" role="listbox">
          {data.length === 0 && <li className="muted">No match</li>}
          {data.slice(0, 10).map((i) => (
            <li key={i.symbol} role="option" aria-selected={false}
                onMouseDown={() => { onPick(i.symbol); setEditing(false); }}>
              <span className="sym">{i.symbol}</span>
              <span className="name">{i.name}</span>
              <span className={`ac-tag ac-${i.asset_class}`}>{i.asset_class}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
