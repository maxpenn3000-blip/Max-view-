import { useEffect, useState } from "react";
import { api } from "../api/client";
import { addInterest, onEvent, type QuoteEvent } from "./bus";

/** Latest real quote for a symbol: last known value first, then live updates. */
export function useQuote(symbol: string | null): QuoteEvent | null {
  const [quote, setQuote] = useState<QuoteEvent | null>(null);
  useEffect(() => {
    setQuote(null);
    if (!symbol) return;
    let alive = true;
    const release = addInterest(symbol);
    const off = onEvent((e) => {
      if (e.type === "quote" && (e as QuoteEvent).symbol === symbol) setQuote(e as QuoteEvent);
    });
    api<Record<string, QuoteEvent | null>>(`/api/quotes/last?symbols=${encodeURIComponent(symbol)}`)
      .then((r) => {
        const q = r[symbol];
        if (alive && q) setQuote((cur) => cur ?? q);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      off();
      release();
    };
  }, [symbol]);
  return quote;
}
