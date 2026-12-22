import { useEffect, useMemo, useRef, useState } from "react";
import type { ChartPayload } from "../api/types";
import { fmtPrice } from "../charts/data";
import type { QuoteEvent } from "../realtime/bus";
import {
  countdown, currentRound, extremeTimes, levelWarning, type Levels, pressure, type RoundSummary, rulerTicks,
  spreadLabels, springStep, summarize, type Tick, volumeRatio,
} from "./model";

// SVG geometry (viewBox units)
const VW = 720, VH = 400, TRACK_X = 360, TOP = 34, BOTTOM = 344;
const GROUND = VH - 26, LEFT_ANCHOR = 40, RIGHT_ANCHOR = VW - 40; // where each team holds the rope
const PULL = 34; // knot deflection off the track at 100/0 % pressure
const BODY_W = 22;
const NOTE_X = TRACK_X - 120; // right edge of the left-hand note column (text-anchor end)
const TRAIL_MAX = 160;
const ROUNDS_MAX = 12;

interface Props {
  symbol: string;
  step: number; // bar length in seconds
  data: ChartPayload | undefined;
  quote: QuoteEvent | null;
  levels: Levels;
  onLevels: (l: Levels) => void;
  /** Set when the levels come from an open paper position: shown read-only. */
  levelsSource?: string | null;
}

const num = (s: string | null | undefined) => (s === null || s === undefined || s === "" ? null : Number(s));
const reducedMotion = () =>
  typeof window !== "undefined" && typeof window.matchMedia === "function"
  && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function TugOfWar({ symbol, step, data, quote, levels, onLevels, levelsSource = null }: Props) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [ticks, setTicks] = useState<Tick[]>([]);
  const [trail, setTrail] = useState<{ price: number; x: number }[]>([]);
  const [rounds, setRounds] = useState<RoundSummary[]>([]);

  // Live price: last trade, else the bid/ask midpoint (labelled), else nothing.
  const qLast = num(quote?.last), qBid = num(quote?.bid), qAsk = num(quote?.ask);
  const livePrice = qLast ?? (qBid !== null && qAsk !== null ? (qBid + qAsk) / 2 : null);
  const priceKind = qLast !== null ? "last" : livePrice !== null ? "mid" : null;

  const candles = useMemo(() => (data?.kind === "candles" ? data.candles : []), [data]);
  const round = currentRound(candles, step, now, livePrice, ticks[0] ?? null);
  const pres = pressure(ticks, round);
  const vr = volumeRatio(candles, round);

  // Clock for the countdown (4 Hz keeps MM:SS honest without heavy re-rendering).
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 250);
    return () => clearInterval(t);
  }, []);

  // New symbol/timeframe: start over.
  useEffect(() => { setTicks([]); setTrail([]); setRounds([]); }, [symbol, step]);

  // Every live quote is a tick of the current round.
  const roundStart = useRef<number | null>(null);
  useEffect(() => {
    if (livePrice === null || !quote) return;
    const t = Date.parse(quote.as_of) / 1000;
    setTicks((cur) => {
      const prev = cur.at(-1);
      if (prev && prev.t === t && prev.price === livePrice) return cur;
      return [...cur.slice(-2000), { t, price: livePrice }];
    });
    setTrail((cur) => [...cur.slice(-(TRAIL_MAX - 1)), { price: livePrice, x: anim.current.x }]);
  }, [quote, livePrice]);

  // Round bookkeeping: stamp a summary when a round's countdown reaches 00:00, then reset.
  const latest = useRef({ round });
  latest.current = { round };
  const stamped = useRef<number | null>(null);
  useEffect(() => {
    const r = latest.current.round;
    if (r && roundStart.current !== null && r.start !== roundStart.current) {
      setTicks((cur) => cur.filter((k) => k.t >= r.start));
      setTrail([]);
    }
    if (r) roundStart.current = r.start;
  }, [round?.start]);
  // Snapshot of the previous render's round with its pressure and volume: at 00:00 the round has
  // already ended in the current render, so the card is stamped from this snapshot.
  const prevRound = useRef<{ round: NonNullable<typeof round>; pres: typeof pres; vr: number | null } | null>(null);
  useEffect(() => {
    const snap = prevRound.current;
    if (snap && now >= snap.round.end && stamped.current !== snap.round.start) {
      stamped.current = snap.round.start;
      setRounds((cur) => [summarize(snap.round, snap.pres, snap.vr), ...cur].slice(0, ROUNDS_MAX));
    }
    if (round && now < round.end) prevRound.current = { round, pres, vr };
  });

  // Vertical price scale: the bar's range plus padding (levels outside it are pinned at the edge).
  const domain = useMemo(() => {
    if (!round) return null;
    const lo = Math.min(round.low, round.open), hi = Math.max(round.high, round.open);
    const pad = Math.max((hi - lo) * 0.3, Math.abs(round.last) * 0.0004, 1e-9);
    return { lo: lo - pad, hi: hi + pad };
  }, [round?.low, round?.high, round?.open, round?.last]);
  const yOf = (p: number) => (domain ? BOTTOM - ((p - domain.lo) / (domain.hi - domain.lo)) * (BOTTOM - TOP) : (TOP + BOTTOM) / 2);

  // ------------------------------------------------------------------ animation (rAF + spring)
  const targetX = TRACK_X + (pres.buyers === null ? 0 : ((50 - pres.buyers) / 50) * PULL);
  const targetY = round ? yOf(round.last) : (TOP + BOTTOM) / 2;
  const vol = vr === null ? 0 : Math.max(0, Math.min(1, vr / 3));
  const lastTickUp = ticks.length > 1 ? Math.sign(ticks.at(-1)!.price - ticks.at(-2)!.price) : 0;
  const g0 = {
    x: targetX, y: targetY, vol, label: round ? fmtPrice(round.last) : "—",
    openY: round ? yOf(round.open) : null, up: round ? round.last >= round.open : true,
    change: round ? round.last - round.open : null, tick: lastTickUp,
  };
  const target = useRef(g0);
  target.current = g0;
  const anim = useRef({ x: TRACK_X, y: (TOP + BOTTOM) / 2, vx: 0, vy: 0 });
  const bull = useRef<SVGPathElement>(null), bear = useRef<SVGPathElement>(null);
  const bullGlow = useRef<SVGPathElement>(null), bearGlow = useRef<SVGPathElement>(null);
  const knot = useRef<SVGCircleElement>(null), body = useRef<SVGRectElement>(null);
  const callout = useRef<SVGGElement>(null), priceText = useRef<SVGTextElement>(null);
  const changeText = useRef<SVGTextElement>(null);

  useEffect(() => {
    let raf = 0, last = performance.now();
    const snap = reducedMotion();
    const frame = (t: number) => {
      const dt = (t - last) / 1000; last = t;
      const a = anim.current, g = target.current;
      if (snap) { a.x = g.x; a.y = g.y; a.vx = a.vy = 0; } else {
        const sx = springStep(a.x, a.vx, g.x, dt), sy = springStep(a.y, a.vy, g.y, dt, 180, 18);
        a.x = sx.pos; a.vx = sx.vel; a.y = sy.pos; a.vy = sy.vel;
      }
      // Slack rope on quiet volume, taut on heavy volume; motion adds a little elastic sag.
      const sag = (1 - g.vol) * 34 + Math.min(30, Math.abs(a.vy) * 0.06 + Math.abs(a.vx) * 0.1);
      const bullD = `M${LEFT_ANCHOR},${GROUND} Q${(LEFT_ANCHOR + a.x) / 2},${(GROUND + a.y) / 2 + sag} ${a.x},${a.y}`;
      const bearD = `M${a.x},${a.y} Q${(RIGHT_ANCHOR + a.x) / 2},${(GROUND + a.y) / 2 + sag} ${RIGHT_ANCHOR},${GROUND}`;
      const w = 3 + 5 * g.vol;
      for (const [el, d] of [[bull, bullD], [bear, bearD], [bullGlow, bullD], [bearGlow, bearD]] as const) {
        el.current?.setAttribute("d", d);
      }
      bull.current?.setAttribute("stroke-width", String(w));
      bear.current?.setAttribute("stroke-width", String(w));
      for (const el of [bullGlow, bearGlow]) {
        el.current?.setAttribute("stroke-width", String(w + 8 + 10 * g.vol));
        el.current?.setAttribute("stroke-opacity", String(0.06 + 0.4 * g.vol));
      }
      knot.current?.setAttribute("cx", String(a.x));
      knot.current?.setAttribute("cy", String(a.y));
      knot.current?.setAttribute("r", String(7 + 3 * g.vol));
      if (body.current) {
        if (g.openY === null) body.current.setAttribute("height", "0");
        else {
          const y0 = Math.min(g.openY, a.y), h = Math.max(1.5, Math.abs(g.openY - a.y));
          body.current.setAttribute("y", String(y0));
          body.current.setAttribute("height", String(h));
          body.current.setAttribute("class", `tug-body ${g.up ? "up" : "down"}`);
        }
      }
      callout.current?.setAttribute("transform", `translate(${TRACK_X + 46} ${a.y})`);
      if (priceText.current && priceText.current.textContent !== g.label) priceText.current.textContent = g.label;
      if (changeText.current) {
        const txt = g.change === null ? "" : `${g.change >= 0 ? "+" : "−"}${fmtPrice(Math.abs(g.change))} since open${g.tick > 0 ? " · ticking up" : g.tick < 0 ? " · ticking down" : ""}`;
        if (changeText.current.textContent !== txt) changeText.current.textContent = txt;
        changeText.current.setAttribute("class", `tug-change ${g.tick > 0 ? "up" : g.tick < 0 ? "down" : ""}`);
      }
      raf = requestAnimationFrame(frame);
    };
    if (typeof requestAnimationFrame === "function") raf = requestAnimationFrame(frame);
    return () => { if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(raf); };
  }, []);

  // ------------------------------------------------------------------ render
  const left = round ? round.end - now : null;
  const xt = extremeTimes(ticks, round);
  // Left-hand note column: High (2 lines), Open (1 line), Low (2 lines), never overlapping.
  const [noteHi, noteOpen, noteLo] = round
    ? spreadLabels([{ y: yOf(round.high) - 6, h: 32 }, { y: yOf(round.open), h: 18 }, { y: yOf(round.low) + 6, h: 32 }], TOP - 20, BOTTOM + 20)
    : [0, 0, 0];
  const buyers = pres.buyers;
  const warn = levelWarning(levels);
  const pins = ([["entry", "ENTRY", "var(--accent)"], ["stop", "SL", "var(--down)"], ["target", "TP", "var(--up)"]] as const)
    .filter(([k]) => levels[k] !== null && levels[k] !== undefined && Number.isFinite(levels[k]));
  const unavailable = data?.kind === "unavailable" || data?.kind === "line";

  return (
    <div className="tug" data-testid="tug-view">
      <div className="tug-top">
        <div className="tug-meter" aria-label={`${pres.label}: buyers ${buyers === null ? "unknown" : buyers.toFixed(0) + "%"}`}>
          <div className="tug-meter-head">
            <b className="tug-bull">BULLS {buyers === null ? "—" : `${buyers.toFixed(0)}%`}</b>
            <span className="tug-method" data-testid="pressure-label">
              <b>{pres.label}</b> <span className="muted">· {pres.method}</span>
            </span>
            <b className="tug-bear">{buyers === null ? "—" : `${(100 - buyers).toFixed(0)}%`} BEARS</b>
          </div>
          <div className="tug-meter-bar" data-testid="meter-bar">
            <div className="tug-meter-scale" aria-hidden="true">{Array.from({ length: 9 }, (_, i) => <span key={i} />)}</div>
            {buyers === null ? <div className="tug-meter-none">insufficient data</div> : <>
              <div className="tug-meter-buy" style={{ width: `${buyers}%` }} />
              <div className="tug-meter-sell" style={{ width: `${100 - buyers}%` }} />
            </>}
          </div>
        </div>
        <details className="tug-legend small">
        <summary>What makes it live?</summary>
        <ol>
          <li>The wicks are memory of where the rope was pulled during this round (its high and low).</li>
          <li>The body stretches or shrinks with every tick, from the open to the live price.</li>
          <li>At 00:00 the round locks into a completed candle, is stamped into Recent Rounds, and the next round begins.</li>
          <li>The rope pulls tighter and glows brighter as volume rises above its 20-bar average.</li>
        </ol>
      </details>
        <div className="tug-clock" data-testid="round-countdown" title="Time until the current bar closes">
          <span className="muted small">time remaining in this round</span>
          <b>{left === null ? "--:--" : countdown(left)}</b>
        </div>
      </div>

      <div className="tug-stage">
        <svg viewBox={`0 0 ${VW} ${VH}`} preserveAspectRatio="xMidYMid meet" role="img"
             aria-label={`Tug-of-war view for ${symbol}`}>
          <defs>
            <filter id="tug-blur" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="4" /></filter>
          </defs>
          <text x={LEFT_ANCHOR - 20} y={VH - 6} className="tug-team bull">BULLS / BUYERS</text>
          <text x={RIGHT_ANCHOR + 20} y={VH - 6} textAnchor="end" className="tug-team bear">BEARS / SELLERS</text>
          <line x1={LEFT_ANCHOR - 24} x2={LEFT_ANCHOR + 24} y1={GROUND + 3} y2={GROUND + 3} className="tug-ground" />
          <line x1={RIGHT_ANCHOR - 24} x2={RIGHT_ANCHOR + 24} y1={GROUND + 3} y2={GROUND + 3} className="tug-ground" />
          {/* the price ruler */}
          <rect x={TRACK_X - 30} y={TOP - 16} width={60} height={BOTTOM - TOP + 32} rx={6} className="tug-ruler" />
          <text x={TRACK_X} y={TOP - 22} textAnchor="middle" className="tug-ruler-title">
            LIVE PRICE{domain ? ` (${fmtPrice(domain.lo)} – ${fmtPrice(domain.hi)})` : ""}</text>
          {domain && rulerTicks(domain.lo, domain.hi).map((v) => (
            <g key={v}>
              <line x1={TRACK_X - 30} x2={TRACK_X - 20} y1={yOf(v)} y2={yOf(v)} className="tug-tick" />
              <line x1={TRACK_X + 20} x2={TRACK_X + 30} y1={yOf(v)} y2={yOf(v)} className="tug-tick" />
              <text x={TRACK_X - 36} y={yOf(v) + 4} textAnchor="end" className="tug-lbl">{fmtPrice(v)}</text>
            </g>
          ))}
          {round && <>
            {/* the forming candle: wicks are memory of where the rope was pulled this round */}
            <line x1={TRACK_X} x2={TRACK_X} y1={yOf(round.high)} y2={yOf(round.low)} className="tug-wick" data-testid="wick" />
            <rect ref={body} x={TRACK_X - BODY_W / 2} width={BODY_W} y={yOf(round.open)} height={1.5}
                  className={`tug-body ${round.last >= round.open ? "up" : "down"}`} data-testid="candle-body" />
            <g data-testid="open-anchor">
              <line x1={TRACK_X - 26} x2={TRACK_X + 26} y1={yOf(round.open)} y2={yOf(round.open)} className="tug-open" />
              <line x1={NOTE_X + 4} x2={TRACK_X - 30} y1={noteOpen!} y2={yOf(round.open)} className="tug-open faint" />
              <text x={NOTE_X} y={noteOpen! + 4} textAnchor="end" className="tug-lbl">
                Open {fmtPrice(round.open)}{round.openSource === "first_tick" ? " (first tick)" : ""}</text>
            </g>
            <g className="tug-ghost" data-testid="high-ghost">
              <path d={`M${TRACK_X - 34},${yOf(round.high) - 6} L${TRACK_X - 34},${yOf(round.high) + 6} L${TRACK_X - 26},${yOf(round.high)} Z`} />
              <line x1={NOTE_X + 4} y1={noteHi! + 4} x2={TRACK_X - 36} y2={yOf(round.high)} className="tug-leader" />
              <text x={NOTE_X} y={noteHi! - 2} textAnchor="end" className="tug-note">
                <tspan x={NOTE_X} dy="0">High {fmtPrice(round.high)}</tspan>
                <tspan x={NOTE_X} dy="13" className="muted">{xt.high === null ? "set before this view opened" : `reached ${countdown(xt.high)} into the round`}</tspan>
              </text>
            </g>
            <g className="tug-ghost" data-testid="low-ghost">
              <path d={`M${TRACK_X - 34},${yOf(round.low) - 6} L${TRACK_X - 34},${yOf(round.low) + 6} L${TRACK_X - 26},${yOf(round.low)} Z`} />
              <line x1={NOTE_X + 4} y1={noteLo! - 4} x2={TRACK_X - 36} y2={yOf(round.low)} className="tug-leader" />
              <text x={NOTE_X} y={noteLo! - 2} textAnchor="end" className="tug-note">
                <tspan x={NOTE_X} dy="0">Low {fmtPrice(round.low)}</tspan>
                <tspan x={NOTE_X} dy="13" className="muted">{xt.low === null ? "set before this view opened" : `reached ${countdown(xt.low)} into the round`}</tspan>
              </text>
            </g>
            <text x={TRACK_X} y={BOTTOM + 28} textAnchor="middle" className="tug-lbl">still forming · locks at 00:00</text>
          </>}
          {round && pins.map(([k, lbl, color]) => {
            const p = levels[k]!, y = yOf(p), off = y < TOP - 10 ? "up" : y > BOTTOM + 10 ? "down" : null;
            const yy = Math.max(TOP - 10, Math.min(BOTTOM + 10, y));
            return (
              <g key={k} data-testid={`pin-${k}`} data-off={off ?? "no"}>
                <line x1={TRACK_X - 30} x2={TRACK_X + 214} y1={yy} y2={yy} stroke={color} strokeWidth={1.5}
                      strokeDasharray={off ? "2 4" : "6 3"} />
                <text x={TRACK_X + 218} y={yy + 4} fill={color} className="tug-lbl">
                  {off === "up" ? "↑ " : off === "down" ? "↓ " : ""}{lbl} {fmtPrice(p)}</text>
              </g>
            );
          })}
          {/* trail: where the knot has been this round, fading with age */}
          {trail.slice(1).map((p, i) => {
            const a = trail[i]!;
            return <line key={i} x1={a.x} y1={yOf(a.price)} x2={p.x} y2={yOf(p.price)} className="tug-trail"
                         strokeOpacity={(0.55 * (i + 1)) / trail.length} />;
          })}
          <path ref={bullGlow} className="tug-rope-glow bull" filter="url(#tug-blur)" fill="none" />
          <path ref={bearGlow} className="tug-rope-glow bear" filter="url(#tug-blur)" fill="none" />
          <path ref={bull} className="tug-rope bull" fill="none" data-testid="rope-bull" />
          <path ref={bear} className="tug-rope bear" fill="none" data-testid="rope-bear" />
          <circle ref={knot} className="tug-knot" cx={TRACK_X} cy={(TOP + BOTTOM) / 2} r={7} />
          <g ref={callout} transform={`translate(${TRACK_X + 46} ${(TOP + BOTTOM) / 2})`}>
            <rect x={0} y={-34} width={160} height={46} rx={6} className="tug-callout" />
            <text x={8} y={-19} className="tug-lbl">LIVE PRICE{priceKind === "mid" ? " (mid)" : ""}</text>
            <text ref={priceText} x={8} y={3} className="tug-price" data-testid="tug-price">—</text>
            <text ref={changeText} x={8} y={28} className="tug-change" />
          </g>
        </svg>
        {unavailable && <div className="pane-overlay">The tug-of-war view needs OHLC candles; this instrument has none.</div>}
        {!unavailable && data && !round && (
          <div className="pane-overlay" role="status">No bar is in progress (market closed or waiting for the
            next bar's first tick). Nothing is simulated.</div>
        )}
      </div>

      <div className="tug-foot small">
        <span data-testid="activity" title="Rope thickness and glow scale with this ratio">
          <span className="tug-activity" style={{ opacity: 0.35 + 0.65 * vol }}>●</span>{" "}
          {vr === null ? "Activity: volume not reported" : `Activity ${vr.toFixed(2)}× 20-bar avg volume`}
        </span>
        <span className="muted">
          {priceKind === "mid" ? "Price = bid/ask midpoint."
            : priceKind === null ? "No live quote stream: values from the candles API (periodic refresh)."
            : quote && `Live ${quote.feed_class} · ${quote.source}`}
          {quote && quote.feed_class !== "realtime" && <b className="warn"> Not real-time.</b>}
        </span>
        <form className="tug-levels" onSubmit={(e) => e.preventDefault()} aria-label="Trade levels"
              title={levelsSource ? "Levels of your open paper position (edit them on the Paper Trading page)"
                : "Manual levels; an open paper position on this symbol replaces them"}>
          {levelsSource && <span className="tag" data-testid="levels-source">{levelsSource}</span>}
          {(["entry", "stop", "target"] as const).map((k) => {
            const name = k === "entry" ? "Entry" : k === "stop" ? "Stop-loss" : "Take-profit";
            return (
              <label key={k}>{k === "entry" ? "Entry" : k === "stop" ? "SL" : "TP"}{" "}
                <input type="number" step="any" aria-label={name} value={levels[k] ?? ""} readOnly={!!levelsSource}
                       onChange={(e) => onLevels({ ...levels, [k]: e.target.value === "" ? null : Number(e.target.value) })} />
              </label>
            );
          })}
          {warn && <span className="warn">{warn}</span>}
        </form>
      </div>

      <div className="tug-rounds" aria-label="Recent rounds" data-testid="recent-rounds">
        {rounds.length === 0 && <span className="muted small">Completed rounds appear here when the countdown reaches 00:00.</span>}
        {rounds.map((r) => (
          <div key={r.start} className={`round-card ${r.close >= r.open ? "up" : "down"}`} data-testid="round-card"
               title={`Values as observed live at the close. The provider's final bar may differ slightly.${r.openSource === "first_tick" ? " Open taken from the first observed tick." : ""}`}>
            <div className="muted">{new Date(r.start * 1000).toISOString().slice(11, 16)} UTC</div>
            <b>{r.changePct >= 0 ? "+" : ""}{r.changePct.toFixed(2)}%</b>
            <div>O {fmtPrice(r.open)} · C {fmtPrice(r.close)}</div>
            <div className="muted">H {fmtPrice(r.high)} · L {fmtPrice(r.low)}</div>
            <div>{r.buyers === null ? "pressure —" : `bulls ${r.buyers.toFixed(0)}%`}{r.volumeRatio !== null && ` · ${r.volumeRatio.toFixed(1)}× vol`}</div>
          </div>
        ))}
      </div>
      <p className="tug-disclaimer small muted">Visualisation, not a trading signal.
        {pres.label === "Price Pressure Proxy" && " The proxy is inferred from price movement, not from actual buy/sell orders."}</p>
    </div>
  );
}
