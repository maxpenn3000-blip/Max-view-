import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import type { PaperAccountPayload } from "../api/types";
import { onEvent } from "../realtime/bus";

/** Refetch every paper query when the server reports a change (fill, lockout, settings…). */
export function usePaperEvents() {
  const qc = useQueryClient();
  useEffect(() => onEvent((e) => {
    if (e.type === "paper.updated") {
      qc.invalidateQueries({ queryKey: ["paper"] });
      qc.invalidateQueries({ queryKey: ["journal"] });
    }
  }), [qc]);
}

/** Account, positions and risk state. Marks are valued server-side from live quotes, so this
 * polls while visible; the numbers are never computed in the browser. */
export function usePaperAccount(refetchMs = 3000) {
  return useQuery({
    queryKey: ["paper", "account"],
    queryFn: () => api<PaperAccountPayload>("/api/paper/account"),
    refetchInterval: refetchMs,
  });
}

export const money = (v: string | number | null | undefined, signed = false): string => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  const s = Math.abs(n).toLocaleString("en-US", { style: "currency", currency: "USD" });
  return n < 0 ? `−${s}` : signed && n > 0 ? `+${s}` : s;
};

export const num = (v: string | number | null | undefined, max = 8): string => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return Number.isFinite(n) ? n.toLocaleString("en-US", { maximumFractionDigits: max }) : "—";
};

export const signClass = (v: string | number | null | undefined) => {
  const n = Number(v);
  return !Number.isFinite(n) || n === 0 ? "" : n > 0 ? "up" : "down";
};

export function newClientId(): string {
  const c = globalThis.crypto;
  return c && "randomUUID" in c ? c.randomUUID() : `t${Date.now()}${Math.random().toString(36).slice(2, 10)}`;
}
