import { useQuery } from "@tanstack/react-query";
import { BaselineSeries, createChart, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { api } from "../api/client";
import type { EquityPoint } from "../api/types";
import { money } from "./usePaper";

/** One value per second, increasing: the chart library requires strictly increasing times. */
export function toSeries(points: EquityPoint[]): { time: UTCTimestamp; value: number }[] {
  const out: { time: UTCTimestamp; value: number }[] = [];
  for (const p of points) {
    const t = Math.floor(new Date(p.ts).getTime() / 1000) as UTCTimestamp;
    const v = Number(p.equity);
    if (!Number.isFinite(v)) continue;
    const prev = out.at(-1);
    if (prev && prev.time >= t) prev.value = v;
    else out.push({ time: t, value: v });
  }
  return out;
}

/** Recorded account equity (snapshots written by the server), against the starting balance. */
export function EquityCurve() {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Baseline"> | null>(null);
  const q = useQuery({
    queryKey: ["paper", "equity"],
    queryFn: () => api<{ points: EquityPoint[]; starting_balance: string }>("/api/paper/equity"),
    refetchInterval: 30_000,
  });

  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, {
      autoSize: true,
      layout: { background: { color: "#121821" }, textColor: "#9aa7b8", attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: "#1b2430" } },
      rightPriceScale: { borderColor: "#222c39" },
      timeScale: { borderColor: "#222c39", timeVisible: true },
      crosshair: { mode: 0 },
    });
    chart.current = c;
    series.current = c.addSeries(BaselineSeries, {
      lineWidth: 2, priceLineVisible: false,
      topLineColor: "#3fb68b", topFillColor1: "rgba(63,182,139,.22)", topFillColor2: "rgba(63,182,139,.02)",
      bottomLineColor: "#ef5a6f", bottomFillColor1: "rgba(239,90,111,.02)", bottomFillColor2: "rgba(239,90,111,.22)",
    });
    return () => { c.remove(); chart.current = null; series.current = null; };
  }, []);

  const base = q.data ? Number(q.data.starting_balance) : null;
  const data = q.data ? toSeries(q.data.points) : [];
  useEffect(() => {
    if (!series.current || base === null) return;
    series.current.applyOptions({ baseValue: { type: "price", price: base } });
    series.current.setData(data);
    chart.current?.timeScale().fitContent();
  }, [q.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const last = data.at(-1)?.value ?? null;
  return (
    <div className="card equity" data-testid="equity-curve">
      <div className="card-head"><h2>Equity curve</h2>
        <span className="muted small">
          {data.length} snapshot{data.length === 1 ? "" : "s"}
          {base !== null && last !== null && <> · {money(last - base, true)} vs start {money(base)}</>}
        </span></div>
      <div className="equity-host" ref={host} aria-label="Equity over time" role="img" />
      {data.length < 2 && <p className="muted small">The curve fills in as the account trades; a point is
        recorded on every fill and each minute while positions are open.</p>}
    </div>
  );
}
