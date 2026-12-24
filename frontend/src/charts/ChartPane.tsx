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
import type {
  AnalysisConf, AnalysisPayload, ChartPayload, Drawing, DrawingPoint, DrawingType, PaneConfig, PriceAlert, Timeframe,
} from "../api/types";
import { DEFAULT_ANALYSIS, TIMEFRAMES } from "../api/types";
import { FeedBadge } from "../components/FeedBadge";
import { usePaperAccount } from "../paper/usePaper";
import { useQuote } from "../realtime/useQuote";
import { TugOfWar } from "../tug/TugOfWar";
import { AnalysisPanel } from "./AnalysisPanel";
import { barAt, type Bar, DOWN, fmtPrice, refetchMs, tfSeconds, toBars, UP } from "./data";
import {
  detectionShapes, DRAWING_POINTS, latestPerKind, drawingShapes, logicalToTime, type Shape, timeToLogical, visibleDetections,
} from "./geometry";
import { IndicatorMenu } from "./IndicatorMenu";
import { indicatorColor, indicatorKey, indicatorLabel, indicatorParam, isOverlay } from "./indicators";
import { PaneSymbolPicker } from "./PaneSymbolPicker";
import { ShapesPrimitive } from "./primitive";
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
const PREFERRED: Timeframe[] = ["15m", "30m", "4h"];
const TOOLS: { type: DrawingType; glyph: string; label: string }[] = [
  { type: "trendline", glyph: "╱", label: "Trend line" },
  { type: "ray", glyph: "↗", label: "Ray" },
  { type: "hline", glyph: "─", label: "Horizontal line" },
  { type: "rect", glyph: "▭", label: "Rectangle" },
  { type: "fib", glyph: "F", label: "Fibonacci retracement" },
  { type: "measure", glyph: "⇕", label: "Measure" },
];
let drawingSeq = 0;
const newId = () => `d${Date.now().toString(36)}${(drawingSeq++).toString(36)}`;

export function ChartPane({ index, pane, onChange, sync, syncEnabled }: Props) {
  const { symbol, timeframe } = pane;
  const step = tfSeconds(timeframe);
  const aconf: AnalysisConf = pane.analysis ?? DEFAULT_ANALYSIS;
  const qc = useQueryClient();
  const [replay, setReplay] = useState<Replay | null>(null);
  const [alertForm, setAlertForm] = useState(false);
  const [panel, setPanel] = useState(false);
  const [indMenu, setIndMenu] = useState(false);
  const [tool, setTool] = useState<DrawingType | null>(null);
  const [draft, setDraft] = useState<DrawingPoint | null>(null);
  const [hover, setHover] = useState<DrawingPoint | null>(null);
  const [selDrawing, setSelDrawing] = useState<string | null>(null);
  const [selDet, setSelDet] = useState<string | null>(null);
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const main = useRef<ISeriesApi<SeriesType> | null>(null);
  const vol = useRef<ISeriesApi<"Histogram"> | null>(null);
  const prim = useRef(new ShapesPrimitive());
  const indSeries = useRef<Map<string, ISeriesApi<SeriesType>[]>>(new Map());
  const shownBars = useRef<{ time: number; value: number }[]>([]);
  const alertLines = useRef<IPriceLine[]>([]);
  const liveLine = useRef<IPriceLine | null>(null);
  const posLines = useRef<IPriceLine[]>([]);
  // Latest values for chart event handlers, which are subscribed once.
  const live = useRef({ replay, tool, draft, pane, onChange, times: [] as number[], step });
  live.current = { replay, tool, draft, pane, onChange, times: live.current.times, step };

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
  // Open paper position on this symbol: its entry/stop/target are drawn on the chart and
  // drive the Tug-of-War pins.
  const paperAcct = usePaperAccount(10_000);
  const paperPos = useMemo(
    () => paperAcct.data?.positions.find((p) => p.symbol === symbol) ?? null,
    [paperAcct.data, symbol]);

  // Analysis (detections + indicators) is computed server-side on closed bars only.
  const modules = aconf.enabled ? aconf.modules.join(",") : "";
  const indParam = indicatorParam(pane.indicators);
  const wantAnalysis = data?.kind === "candles" && (modules !== "" || indParam !== "");
  const an = useQuery({
    queryKey: ["analysis", symbol, timeframe, modules, indParam],
    queryFn: () => api<AnalysisPayload>(
      `/api/analysis?symbol=${encodeURIComponent(symbol)}&tf=${timeframe}&limit=500`
      + `&modules=${encodeURIComponent(modules)}&indicators=${encodeURIComponent(indParam)}`),
    enabled: wantAnalysis,
    refetchInterval: replay ? false : 60_000,
    retry: false,
  });
  const analysis = wantAnalysis ? an.data : undefined;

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
      indSeries.current = new Map();
      alertLines.current = [];
      posLines.current = [];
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
    const p = prim.current;
    s.attachPrimitive(p);
    main.current = s;
    return () => {
      // On unmount the chart itself is already gone (its effect cleans up first):
      // touching it then throws and would take the whole app down.
      if (chart.current === c) {
        s.detachPrimitive(p);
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
  const shown = useMemo(() => {
    if (!full) return null;
    return replay?.phase === "run" ? replay.bars.slice(0, replay.idx + 1) : full.bars;
  }, [full, replay]);
  useEffect(() => {
    const c = chart.current;
    const s = main.current;
    if (!c || !s || !data) return;
    if (data.kind === "line") {
      const pts = data.points.map((p) => ({ time: ts(p.t), value: Number(p.v) }));
      (s as ISeriesApi<"Line">).setData(pts);
      shownBars.current = pts.map((p) => ({ time: p.time, value: p.value }));
      live.current.times = pts.map((p) => p.time);
      return;
    }
    if (!full || !shown) return;
    (s as ISeriesApi<"Candlestick">).setData(shown.map((b) => ({ ...b, time: ts(b.time) })));
    shownBars.current = shown.map((b) => ({ time: b.time, value: b.close }));
    live.current.times = shown.map((b) => b.time);
    if (full.volume) {
      if (!vol.current) {
        vol.current = c.addSeries(HistogramSeries, {
          priceScaleId: "", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false,
        });
        vol.current.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
      vol.current.setData(full.volume.slice(0, shown.length).map((v) => ({ ...v, time: ts(v.time) })));
    } else if (vol.current) {
      c.removeSeries(vol.current);
      vol.current = null;
    }
  }, [data, full, shown, kind]);

  // Close time of the last shown bar during replay: nothing after it may be displayed.
  const asOf = replay?.phase === "run" ? replay.bars[replay.idx]!.time + step : null;

  // ---------------------------------------------------------------- overlays
  const dets = useMemo(() => (aconf.enabled && analysis?.kind === "analysis"
    ? visibleDetections(analysis.detections, { asOf, showInvalidated: aconf.show_invalidated })
    : []), [analysis, aconf.enabled, aconf.show_invalidated, asOf]);

  useEffect(() => {
    if (!shown) return;
    const shapes: Shape[] = [];
    // Selected detection last so it paints on top.
    const onChart = latestPerKind(dets, aconf.max_per_kind ?? 3, selDet);
    for (const d of onChart) if (d.id !== selDet) shapes.push(...detectionShapes(d, step, asOf));
    const sel = dets.find((d) => d.id === selDet);
    if (sel) shapes.push(...detectionShapes(sel, step, asOf, true));
    for (const dr of pane.drawings) shapes.push(...drawingShapes(dr, step, dr.id === selDrawing));
    if (tool && draft && hover) {
      shapes.push(...drawingShapes({ id: "__draft", type: tool, points: [draft, hover] }, step));
    }
    prim.current.setShapes(shapes, shown.map((b) => b.time), step);
  }, [dets, aconf.max_per_kind, selDet, pane.drawings, selDrawing, tool, draft, hover, shown, step, asOf, kind]);

  // Indicator series: overlays on the price pane, oscillators in their own panes.
  const indStructure = pane.indicators.map((c, i) => `${indicatorKey(c)}|${indicatorColor(c, i)}`).join(";");
  useEffect(() => {
    const c = chart.current;
    if (!c || kind !== "candles") return;
    const made = new Map<string, ISeriesApi<SeriesType>[]>();
    let paneIdx = 0;
    pane.indicators.forEach((conf, i) => {
      const key = indicatorKey(conf);
      if (made.has(key)) return;
      const color = indicatorColor(conf, i);
      const opts = { color, lineWidth: 1 as const, priceLineVisible: false, lastValueVisible: true, title: indicatorLabel(conf) };
      if (isOverlay(conf)) {
        made.set(key, [c.addSeries(LineSeries, opts, 0)]);
        return;
      }
      paneIdx += 1;
      const list: ISeriesApi<SeriesType>[] = [];
      if (conf.type === "macd") {
        list.push(c.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false, title: "hist" }, paneIdx));
        list.push(c.addSeries(LineSeries, { ...opts, title: "MACD" }, paneIdx));
        list.push(c.addSeries(LineSeries, { ...opts, color: "#ef8a3b", title: "signal" }, paneIdx));
      } else if (conf.type === "rvol") {
        const s = c.addSeries(HistogramSeries, { color, priceLineVisible: false, title: indicatorLabel(conf) }, paneIdx);
        s.createPriceLine({ price: 1, color: "#56657a", lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: false, title: "" });
        list.push(s);
      } else {
        const s = c.addSeries(LineSeries, opts, paneIdx);
        if (conf.type === "rsi") {
          for (const lvl of [70, 30]) {
            s.createPriceLine({ price: lvl, color: "#56657a", lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "" });
          }
        }
        list.push(s);
      }
      made.set(key, list);
    });
    // Size sub-panes once they all exist, so earlier ones are not squeezed by later ones.
    const panes = c.panes();
    for (let i = 1; i <= paneIdx; i++) panes[i]?.setHeight(110);
    indSeries.current = made;
    return () => {
      if (chart.current !== c) return;
      for (const list of made.values()) for (const s of list) c.removeSeries(s);
      for (let i = c.panes().length - 1; i > 0; i--) c.removePane(i);
      indSeries.current = new Map();
    };
  }, [indStructure, kind, symbol]);

  useEffect(() => {
    const ind = analysis?.kind === "analysis" ? analysis.indicators : {};
    const last = asOf === null ? Infinity : asOf - step; // bar open time of the shown bar
    const pts = (arr: { t: number; v: number }[] | undefined) =>
      (arr ?? []).filter((p) => p.t <= last).map((p) => ({ time: ts(p.t), value: p.v }));
    for (const [key, list] of indSeries.current) {
      const comps = ind[key];
      if (key === "macd") {
        const [hist, line, sig] = list;
        (hist as ISeriesApi<"Histogram"> | undefined)?.setData(pts(comps?.histogram).map((p) => ({
          ...p, color: p.value >= 0 ? `${UP}99` : `${DOWN}99` })));
        line?.setData(pts(comps?.macd));
        sig?.setData(pts(comps?.signal));
      } else {
        list[0]?.setData(pts(comps?.value));
      }
    }
  }, [analysis, indStructure, asOf, step, kind]);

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

  useEffect(() => {
    const s = main.current;
    if (!s) return;
    for (const l of posLines.current) s.removePriceLine(l);
    posLines.current = [];
    if (replay || !paperPos) return;
    const label = `paper ${paperPos.side}`;
    const mk = (price: string | null | undefined, color: string, style: LineStyle, title: string) => {
      if (price) posLines.current.push(s.createPriceLine({
        price: Number(price), color, lineStyle: style, lineWidth: 1, axisLabelVisible: true, title }));
    };
    mk(paperPos.entry_price, "#9aa7b8", LineStyle.Solid, `${label} entry`);
    mk(paperPos.stop_loss, "#eb6263", LineStyle.Dashed, paperPos.trailing_stop ? "Trail SL" : "SL");
    mk(paperPos.take_profit, "#519ced", LineStyle.Dashed, "TP");
  }, [paperPos, replay, kind, symbol]);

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

  // ---------------------------------------------------------------- pointer: sync, replay pick, drawing, selection
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const toPoint = (pt: { x: number; y: number } | undefined): DrawingPoint | null => {
      const s = main.current;
      if (!pt || !s) return null;
      const price = s.coordinateToPrice(pt.y);
      const logical = c.timeScale().coordinateToLogical(pt.x);
      if (price === null || logical === null) return null;
      const t = logicalToTime(live.current.times, logical, live.current.step);
      return t === null ? null : { t, p: String(Number(price.toPrecision(10))) };
    };
    const move = (p: MouseEventParams) => {
      if (live.current.tool && live.current.draft) setHover(toPoint(p.point));
      if (!p.sourceEvent) return; // ignore moves we caused programmatically
      sync.publish(index, p.time === undefined ? null : Number(p.time));
    };
    // Replay start uses the library's click (single clicks only).
    const click = (p: MouseEventParams) => {
      const { replay: r } = live.current;
      if (r?.phase !== "pick" || p.time === undefined || !full) return;
      const idx = barAt(full.bars, Number(p.time));
      if (idx >= 0) setReplay({ phase: "run", idx, playing: false, speed: 2, bars: full.bars });
    };
    // Drawing and selection use native clicks: the library swallows a second click that
    // comes within 500 ms of the first (it is neither a click nor a double click then),
    // which is exactly how the end point of a line is placed.
    const el = host.current;
    let down: { x: number; y: number } | null = null;
    const onDown = (e: MouseEvent) => { down = { x: e.clientX, y: e.clientY }; };
    const onDomClick = (e: MouseEvent) => {
      if (!el || live.current.replay?.phase === "pick") return;
      if (down && Math.abs(e.clientX - down.x) + Math.abs(e.clientY - down.y) > 5) return; // a pan, not a click
      const rect = el.getBoundingClientRect();
      const pt = { x: e.clientX - rect.left, y: e.clientY - rect.top };
      if (pt.x > c.timeScale().width() || pt.y > (c.panes()[0]?.getHeight() ?? Infinity)) return; // price pane only
      const { tool: tl, draft: df, pane: pn, onChange: change } = live.current;
      if (tl) {
        const at = toPoint(pt);
        if (!at) return;
        if (DRAWING_POINTS[tl] === 1 || df) {
          const dr: Drawing = { id: newId(), type: tl, points: df ? [df, at] : [at] };
          change({ ...pn, drawings: [...pn.drawings, dr] });
          setDraft(null);
          setHover(null);
          setTool(null);
          setSelDrawing(dr.id);
        } else {
          setDraft(at);
          setHover(at);
        }
        return;
      }
      const id = prim.current.pick(pt.x, pt.y);
      if (id && pn.drawings.some((d) => d.id === id)) {
        setSelDrawing(id);
      } else if (id) {
        setSelDrawing(null);
        setSelDet(id);
        setPanel(true);
      } else {
        setSelDrawing(null);
      }
    };
    el?.addEventListener("mousedown", onDown);
    el?.addEventListener("click", onDomClick);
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
      el?.removeEventListener("mousedown", onDown);
      el?.removeEventListener("click", onDomClick);
      off();
    };
  }, [sync, index, syncEnabled, full]);

  const deleteDrawing = (id: string) => {
    onChange({ ...pane, drawings: pane.drawings.filter((d) => d.id !== id) });
    setSelDrawing(null);
  };

  // Keyboard: Delete removes the selected drawing, Escape cancels the current tool.
  useEffect(() => {
    if (!selDrawing && !tool) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName)) return;
      if (e.key === "Escape") {
        setTool(null);
        setDraft(null);
        setHover(null);
        setSelDrawing(null);
      } else if ((e.key === "Delete" || e.key === "Backspace") && selDrawing) {
        e.preventDefault();
        deleteDrawing(selDrawing);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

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

  // A new symbol or timeframe ends replay and any drawing in progress.
  useEffect(() => {
    setReplay(null);
    setSelDet(null);
    setDraft(null);
    setTool(null);
  }, [symbol, timeframe]);

  const selectDetection = (id: string | null) => {
    setSelDet(id);
    const d = dets.find((x) => x.id === id);
    const c = chart.current;
    if (!d || !c || !shown) return;
    const times = shown.map((b) => b.time);
    const l0 = timeToLogical(times, Date.parse(d.bar_range[0]) / 1000, step);
    const l1 = timeToLogical(times, Date.parse(d.bar_range[1]) / 1000, step);
    if (l0 === null || l1 === null) return;
    const span = Math.max(60, l1 - l0 + 40);
    const mid = (l0 + l1) / 2;
    c.timeScale().setVisibleLogicalRange({ from: mid - span / 2, to: Math.min(times.length + 5, mid + span / 2) });
  };

  const err = q.error instanceof ApiError ? q.error : null;
  const prov = data?.provenance;
  const replayBar = replay?.phase === "run" ? replay.bars[replay.idx] : null;
  const canAnalyse = data?.kind === "candles";
  const tug = pane.view === "tug" && !replay;

  return (
    <section className="pane" data-pane={index} data-symbol={symbol} data-timeframe={timeframe}>
      <header className="pane-head">
        <PaneSymbolPicker symbol={symbol} onPick={(s) => onChange({ ...pane, symbol: s, drawings: [] })} />
        <div className="tf-row" role="group" aria-label="Timeframe">
          {TIMEFRAMES.map((tf) => (
            <button key={tf} className={`tf ${tf === timeframe ? "on" : ""} ${PREFERRED.includes(tf) ? "pref" : ""}`}
                    aria-pressed={tf === timeframe}
                    title={PREFERRED.includes(tf) ? "Preferred analysis timeframe" : undefined}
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
          <div className="view-toggle" role="group" aria-label="View">
            <button className={`secondary sm ${!tug ? "on" : ""}`} aria-pressed={!tug}
                    onClick={() => onChange({ ...pane, view: "candles" })}>Candles</button>
            <button className={`secondary sm ${tug ? "on" : ""}`} aria-pressed={tug} disabled={!!replay}
                    title={replay ? "Exit replay first: the tug-of-war view shows the live bar" : "Tug-of-War view: same data, live bar as a contest"}
                    onClick={() => { onChange({ ...pane, view: "tug" }); setTool(null); setDraft(null); }}>Tug-of-War</button>
          </div>
          {canAnalyse && (
            <span className="menu-wrap">
              <button className={`secondary sm ${indMenu ? "on" : ""}`} onClick={() => setIndMenu((v) => !v)}
                      aria-expanded={indMenu}>Indicators{pane.indicators.length ? ` (${pane.indicators.length})` : ""}</button>
              {indMenu && (
                <IndicatorMenu list={pane.indicators} onChange={(list) => onChange({ ...pane, indicators: list })}
                               onClose={() => setIndMenu(false)} />
              )}
            </span>
          )}
          {canAnalyse && (
            <button className={`secondary sm ${panel ? "on" : ""}`} onClick={() => setPanel((v) => !v)}
                    aria-pressed={panel}>
              Analysis{aconf.enabled && analysis?.kind === "analysis" ? ` (${dets.length})` : ""}
            </button>
          )}
          {canAnalyse && !replay && (
            <button className="secondary sm" onClick={() => setAlertForm((v) => !v)}>Alert</button>
          )}
          {canAnalyse && !tug && (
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
        <div className={`chart-col ${tug ? "tug-mode" : ""}`}>
          {tug && (
            <TugOfWar symbol={symbol} step={step} data={data} quote={quote}
                      levels={paperPos ? {
                        entry: Number(paperPos.entry_price),
                        stop: paperPos.stop_loss ? Number(paperPos.stop_loss) : null,
                        target: paperPos.take_profit ? Number(paperPos.take_profit) : null,
                      } : pane.levels ?? {}}
                      levelsSource={paperPos ? `paper ${paperPos.side} ${Number(paperPos.qty)}` : null}
                      onLevels={(levels) => { if (!paperPos) onChange({ ...pane, levels }); }} />
          )}
          <div ref={host} className={`chart-host ${tool ? "drawing" : ""}`} />
          {canAnalyse && (
            <div className="draw-tools" role="toolbar" aria-label="Drawing tools">
              {TOOLS.map((t) => (
                <button key={t.type} className={`tool ${tool === t.type ? "on" : ""}`} title={t.label}
                        aria-label={t.label} aria-pressed={tool === t.type}
                        onClick={() => { setTool(tool === t.type ? null : t.type); setDraft(null); setHover(null); }}>
                  {t.glyph}
                </button>
              ))}
              <button className="tool" title="Delete selected drawing (Del)" aria-label="Delete selected drawing"
                      disabled={!selDrawing} onClick={() => selDrawing && deleteDrawing(selDrawing)}>⌫</button>
              <button className="tool" title="Remove all drawings" aria-label="Remove all drawings"
                      disabled={pane.drawings.length === 0}
                      onClick={() => { onChange({ ...pane, drawings: [] }); setSelDrawing(null); }}>✕</button>
            </div>
          )}
          {tool && (
            <div className="draw-hint small" role="status">
              {TOOLS.find((t) => t.type === tool)!.label}: {DRAWING_POINTS[tool] === 1 || draft ? "click to place" : "click the first point"} · Esc cancels
            </div>
          )}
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
        {panel && canAnalyse && (
          <AnalysisPanel conf={aconf} onConf={(a) => onChange({ ...pane, analysis: a })} data={analysis}
                         detections={dets} asOf={asOf} loading={an.isFetching && !analysis}
                         error={an.error ? (an.error as Error).message : null}
                         selected={selDet} onSelect={selectDetection} onClose={() => setPanel(false)} />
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
          {aconf.enabled && canAnalyse && <span className="muted">overlays: pattern detection, not signals</span>}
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
