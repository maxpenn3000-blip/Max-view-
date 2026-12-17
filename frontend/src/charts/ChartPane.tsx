import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  LineSeries,
  LineStyle,
  type MouseEventParams,
  type SeriesType,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { ChartPayload, PaneConfig, PriceAlert, Timeframe } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import { FeedBadge } from "../components/FeedBadge";
import { useQuote } from "../realtime/useQuote";
import { barAt, type Bar, DOWN, fmtPrice, refetchMs, toBars, UP } from "./data";
import { PaneSymbolPicker } from "./PaneSymbolPicker";
import type { CrosshairSync } from "./sync";

interface Props {
  index: number;
  pane: PaneConfig;
  onChange: (p: PaneConfig) => void;
  sync: CrosshairSync;
  syncEnabled: boolean;
}

type Replay = { phase: "pick" } | { phase: "run"; idx: number; playing: boolean; speed: number; bars: Bar[] };

const ts = (t: number) => t as UTCTimestamp;

export function ChartPane({ index, pane, onChange, sync, syncEnabled }: Props) {
  const { symbol, timeframe } = pane;
  const qc = useQueryClient();
  const [replay, setReplay] = useState<Replay | null>(null);
  const [alertForm, setAlertForm] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const main = useRef<ISeriesApi<SeriesType> | null>(null);
  const vol = useRef<ISeriesApi<"Histogram"> | null>(null);
  const shownBars = useRef<{ time: number; value: number }[]>([]);
  const alertLines = useRef<IPriceLine[]>([]);
  const liveLine = useRef<IPriceLine | null>(null);
  const replayRef = useRef(replay);
  replayRef.current = replay;

  const q = useQuery({
    queryKey: ["candles", symbol, timeframe],
    queryFn: () => api<ChartPayload>(
      `/api/candles?symbol=${encodeURIComponent(symbol)}&tf=${timeframe}&limit=500`),
    refetchInterval: replay ? false : refetchMs(timeframe),
    retry: false,
  });
  const data = q.data;
  const quote = useQuote(data?.kind === "candles" ? symbol : null);
  const alerts = useQuery({
    queryKey: ["alerts", "active"],
    queryFn: () => api<PriceAlert[]>("/api/alerts?status=active"),
  });
  const myAlerts = useMemo(
    () => (alerts.data ?? []).filter((a) => a.symbol === symbol), [alerts.data, symbol]);

  // ---------------------------------------------------------------- chart lifecycle
  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, {
      autoSize: true,
      layout: { background: { color: "#0b0f14" }, textColor: "#9aa7b8", attributionLogo: true },
      grid: { vertLines: { color: "#18202b" }, horzLines: { color: "#18202b" } },
      rightPriceScale: { borderColor: "#222c39" },
      timeScale: { borderColor: "#222c39", timeVisible: true, secondsVisible: false },
      crosshair: { mode: 0 },
    });
    chart.current = c;
    return () => {
      c.remove();
      chart.current = null;
      main.current = null;
      vol.current = null;
      alertLines.current = [];
      liveLine.current = null;
    };
  }, []);

  // Series type follows the payload kind (candles vs a FRED line).
  const kind = data?.kind;
  useEffect(() => {
    const c = chart.current;
    if (!c || !kind || kind === "unavailable") return;
    const s = kind === "line"
      ? c.addSeries(LineSeries, { color: "#6f8fb8", lineWidth: 2 })
      : c.addSeries(CandlestickSeries, {
        upColor: UP, downColor: DOWN, borderVisible: false, wickUpColor: UP, wickDownColor: DOWN,
      });
    main.current = s;
    return () => {
      // On unmount the chart itself is already gone (its effect cleans up first):
      // touching it then throws and would take the whole app down.
      if (chart.current === c) {
        c.removeSeries(s);
        if (vol.current) c.removeSeries(vol.current);
      }
      main.current = null;
      vol.current = null;
      alertLines.current = [];
      liveLine.current = null;
    };
  }, [kind, symbol]);

  // ---------------------------------------------------------------- data -> series
  const full = useMemo(() => (data?.kind === "candles" ? toBars(data.candles) : null), [data]);
  useEffect(() => {
    const c = chart.current;
    const s = main.current;
    if (!c || !s || !data) return;
    if (data.kind === "line") {
      const pts = data.points.map((p) => ({ time: ts(p.t), value: Number(p.v) }));
      (s as ISeriesApi<"Line">).setData(pts);
      shownBars.current = pts.map((p) => ({ time: p.time, value: p.value }));
      return;
    }
    if (!full) return;
    const bars = replay?.phase === "run" ? replay.bars.slice(0, replay.idx + 1) : full.bars;
    (s as ISeriesApi<"Candlestick">).setData(bars.map((b) => ({ ...b, time: ts(b.time) })));
    shownBars.current = bars.map((b) => ({ time: b.time, value: b.close }));
    if (full.volume) {
      if (!vol.current) {
        vol.current = c.addSeries(HistogramSeries, {
          priceScaleId: "", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false,
        });
        vol.current.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
      const n = bars.length;
      vol.current.setData(full.volume.slice(0, n).map((v) => ({ ...v, time: ts(v.time) })));
    } else if (vol.current) {
      c.removeSeries(vol.current);
      vol.current = null;
    }
  }, [data, full, replay]);

  // Alert levels and the live price as horizontal lines (hidden during replay).
  useEffect(() => {
    const s = main.current;
    if (!s) return;
    for (const l of alertLines.current) s.removePriceLine(l);
    alertLines.current = replay ? [] : myAlerts.map((a) => s.createPriceLine({
      price: Number(a.price), color: "#e3a33b", lineStyle: LineStyle.Dashed, lineWidth: 1,
      axisLabelVisible: true, title: `alert ${a.direction === "above" ? "↑" : "↓"}`,
    }));
  }, [myAlerts, replay, kind, symbol]);

  const livePrice = quote?.last ?? (quote?.bid && quote?.ask
    ? String((Number(quote.bid) + Number(quote.ask)) / 2) : null);
  useEffect(() => {
    const s = main.current;
    if (!s) return;
    if (liveLine.current) s.removePriceLine(liveLine.current);
    liveLine.current = null;
    if (livePrice && !replay && quote?.source === data?.source) {
      liveLine.current = s.createPriceLine({
        price: Number(livePrice), color: "#4c8dff", lineStyle: LineStyle.Dotted, lineWidth: 1,
        axisLabelVisible: true, title: "live",
      });
    }
  }, [livePrice, replay, quote?.source, data?.source, kind]);

  // ---------------------------------------------------------------- crosshair sync + clicks
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const move = (p: MouseEventParams) => {
      if (!p.sourceEvent) return; // ignore moves we caused programmatically
      sync.publish(index, p.time === undefined ? null : Number(p.time));
    };
    const click = (p: MouseEventParams) => {
      const r = replayRef.current;
      if (r?.phase !== "pick" || p.time === undefined || !full) return;
      const idx = barAt(full.bars, Number(p.time));
      if (idx >= 0) setReplay({ phase: "run", idx, playing: false, speed: 2, bars: full.bars });
    };
    c.subscribeCrosshairMove(move);
    c.subscribeClick(click);
    const off = sync.subscribe((from, time) => {
      if (from === index || !syncEnabled || !main.current) return;
      if (time === null) return c.clearCrosshairPosition();
      const bar = shownBars.current[barAt(shownBars.current, time)];
      if (!bar) return c.clearCrosshairPosition();
      c.setCrosshairPosition(bar.value, ts(bar.time), main.current);
    });
    return () => {
      c.unsubscribeCrosshairMove(move);
      c.unsubscribeClick(click);
      off();
    };
  }, [sync, index, syncEnabled, full]);

  // ---------------------------------------------------------------- replay clock
  useEffect(() => {
    if (replay?.phase !== "run" || !replay.playing) return;
    const t = setInterval(() => {
      setReplay((r) => {
        if (r?.phase !== "run") return r;
        if (r.idx >= r.bars.length - 1) return { ...r, playing: false };
        return { ...r, idx: r.idx + 1 };
      });
    }, 1000 / replay.speed);
    return () => clearInterval(t);
  }, [replay?.phase, replay?.phase === "run" && replay.playing, replay?.phase === "run" && replay.speed]);

  // A new symbol or timeframe ends replay.
  useEffect(() => setReplay(null), [symbol, timeframe]);

  const err = q.error instanceof ApiError ? q.error : null;
  const prov = data?.provenance;
  const replayBar = replay?.phase === "run" ? replay.bars[replay.idx] : null;

  return (
    <section className="pane" data-pane={index} data-symbol={symbol} data-timeframe={timeframe}>
      <header className="pane-head">
        <PaneSymbolPicker symbol={symbol} onPick={(s) => onChange({ ...pane, symbol: s, drawings: [] })} />
        <div className="tf-row" role="group" aria-label="Timeframe">
          {TIMEFRAMES.map((tf) => (
            <button key={tf} className={`tf ${tf === timeframe ? "on" : ""}`}
                    aria-pressed={tf === timeframe}
                    onClick={() => onChange({ ...pane, timeframe: tf as Timeframe })}>{tf}</button>
          ))}
        </div>
        {prov && <FeedBadge feed={replay ? "historical" : prov.feed_class} delaySeconds={prov.delay_seconds} />}
        {data?.source && <span className="src" title={prov?.note ?? ""}>via {data.source}</span>}
        {quote && !replay && (
          <span className="quote" data-testid="live-quote" title={`as of ${quote.as_of} via ${quote.source}`}>
            <b>{fmtPrice(quote.last ?? null)}</b>
            <span className="muted"> bid {fmtPrice(quote.bid)} · ask {fmtPrice(quote.ask)}</span>
          </span>
        )}
        <div className="pane-tools">
          {data?.kind === "candles" && !replay && (
            <button className="secondary sm" onClick={() => setAlertForm((v) => !v)}>Alert</button>
          )}
          {data?.kind === "candles" && (
            <button className={`secondary sm ${replay ? "on" : ""}`}
                    onClick={() => setReplay(replay ? null : { phase: "pick" })}>
              {replay ? "Exit replay" : "Replay"}
            </button>
          )}
        </div>
      </header>

      {replay && (
        <div className="replay-bar" role="status">
          <span className="replay-tag">REPLAY</span>
          {replay.phase === "pick" ? (
            <span>Click a bar on the chart to start replaying from there. Historical bars only — no live data.</span>
          ) : (
            <>
              <button className="secondary sm" onClick={() => setReplay({ ...replay, playing: !replay.playing })}>
                {replay.playing ? "Pause" : "Play"}
              </button>
              <button className="secondary sm" disabled={replay.idx >= replay.bars.length - 1}
                      onClick={() => setReplay({ ...replay, idx: replay.idx + 1, playing: false })}>Step ▸</button>
              <select aria-label="Replay speed" value={replay.speed}
                      onChange={(e) => setReplay({ ...replay, speed: Number(e.target.value) })}>
                {[1, 2, 5, 10].map((s) => <option key={s} value={s}>{s} bar/s</option>)}
              </select>
              <span className="muted small">
                bar {replay.idx + 1}/{replay.bars.length}
                {replayBar && ` · ${new Date(replayBar.time * 1000).toISOString().slice(0, 16).replace("T", " ")} UTC`}
              </span>
            </>
          )}
        </div>
      )}

      {alertForm && !replay && (
        <AlertForm symbol={symbol} suggested={livePrice ?? (full?.bars.at(-1)?.close ?? null)}
                   onDone={() => {
                     setAlertForm(false);
                     qc.invalidateQueries({ queryKey: ["alerts"] });
                   }} />
      )}

      <div className="pane-body">
        <div ref={host} className="chart-host" />
        {q.isLoading && <div className="pane-overlay">Loading {symbol} {timeframe}…</div>}
        {err && (
          <div className="pane-overlay error" role="alert">
            <p>No data: {err.status === 502 ? "every source for this instrument failed." : err.message}</p>
            <p className="muted small">Nothing is drawn rather than a guess. Retrying automatically.</p>
          </div>
        )}
        {data?.kind === "unavailable" && (
          <div className="pane-overlay" role="status">
            <p>{data.reason}</p>
            {data.mapped_sources && data.mapped_sources.length > 0 && (
              <p className="muted small">Mapped sources (not active yet): {data.mapped_sources.join(", ")}</p>
            )}
            {data.proxies && data.proxies.length > 0 && (
              <p>Related instruments with data:{" "}
                {data.proxies.map((p) => (
                  <button key={p} className="secondary sm" onClick={() => onChange({ ...pane, symbol: p })}>{p}</button>
                ))}
              </p>
            )}
          </div>
        )}
      </div>

      {data && data.kind !== "unavailable" && (
        <footer className="pane-foot">
          {data.derived_from && <span>{timeframe} built from {data.derived_from} bars</span>}
          {(data.gaps?.length ?? 0) > 0 && <span className="warn">{data.gaps!.length} gap(s) — not filled</span>}
          {(data.attempts?.length ?? 0) > 0 && (
            <span className="warn" title={data.attempts!.map((a) => a.error).join("\n")}>
              failover: {data.attempts!.map((a) => a.source).join(", ")} unavailable
            </span>
          )}
          {data.notes?.filter((n) => !n.includes("built from")).map((n) => <span key={n} className="muted">{n}</span>)}
          <span className="muted">times UTC</span>
        </footer>
      )}
    </section>
  );
}

function AlertForm({ symbol, suggested, onDone }: {
  symbol: string; suggested: string | number | null; onDone: () => void;
}) {
  const [direction, setDirection] = useState<"above" | "below">("above");
  const [price, setPrice] = useState(suggested === null ? "" : String(suggested));
  const create = useMutation({
    mutationFn: () => api<PriceAlert>("/api/alerts", {
      method: "POST", body: JSON.stringify({ symbol, direction, price }),
    }),
    onSuccess: onDone,
  });
  return (
    <form className="alert-form" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
      <span>Alert when {symbol}</span>
      <select aria-label="Direction" value={direction} onChange={(e) => setDirection(e.target.value as "above" | "below")}>
        <option value="above">crosses above</option>
        <option value="below">crosses below</option>
      </select>
      <input aria-label="Alert price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
      <button className="sm" type="submit" disabled={create.isPending || !price}>Create</button>
      {create.error && <span className="error small">{(create.error as Error).message}</span>}
      <span className="muted small">Triggers only on real quotes, never on replay or simulated data.</span>
    </form>
  );
}
