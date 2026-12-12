import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Instrument } from "../api/types";

export function SymbolSearch() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const term = q.trim();
  const { data } = useQuery({
    queryKey: ["search", term],
    queryFn: () => api<Instrument[]>(`/api/instruments?q=${encodeURIComponent(term)}`),
    enabled: term.length >= 1,
    staleTime: 60_000,
  });
  return (
    <div className="symbol-search">
      <input
        aria-label="Search symbols"
        placeholder="Search symbols across all markets…"
        value={q}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
      />
      {open && term && data && (
        <ul className="search-results" role="listbox">
          {data.length === 0 && <li className="muted">No instruments match “{term}”.</li>}
          {data.slice(0, 12).map((i) => (
            <li key={i.symbol} role="option" aria-selected={false}
                onMouseDown={() => navigate(`/markets?symbol=${encodeURIComponent(i.symbol)}`)}>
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
