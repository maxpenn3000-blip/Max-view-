"""Run indicators and detectors over closed bars. Pure and deterministic:
the same candles and parameters always give the same output."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.domain import Candle, Timeframe
from app.ta import indicators as ind
from app.ta.model import DISCLAIMER, ENGINE_VERSION, Detection, Kind
from app.ta.orb import opening_range_breakouts
from app.ta.series import Bars
from app.ta.structure import find_swings, structure, swing_detections
from app.ta.zones import (
    equal_levels,
    fair_value_gaps,
    fibonacci,
    support_resistance,
    volume_spikes,
)

DEFAULT_PARAMS: dict[str, Any] = {
    "left": 3, "right": 3,  # swing definition
    "atr_period": 14,
    "ob_lookback": 20,
    "fvg_min_atr": 0.1,
    "eq_tol_atr": 0.1,
    "sr_tol_atr": 0.5, "sr_min_touches": 3, "sr_max_levels": 8,
    "fib_min_atr": 3.0,
    "orb_minutes": 30,
    "vol_spike_rvol": 2.5, "vol_lookback": 20,
    "warmup_bars": 50,
}

MODULES = ("swings", "structure", "order_blocks", "liquidity_sweeps", "fvg", "equal_levels",
           "support_resistance", "fibonacci", "orb", "volume")
DEFAULT_MODULES = ("structure", "order_blocks", "liquidity_sweeps", "fvg", "equal_levels",
                   "support_resistance", "fibonacci", "orb", "volume")
MODULE_KINDS = {
    "swings": {Kind.SWING_HIGH, Kind.SWING_LOW},
    "structure": {Kind.BOS, Kind.CHOCH},
    "order_blocks": {Kind.ORDER_BLOCK},
    "liquidity_sweeps": {Kind.LIQUIDITY_SWEEP},
    "fvg": {Kind.FVG},
    "equal_levels": {Kind.EQUAL_HIGHS, Kind.EQUAL_LOWS},
    "support_resistance": {Kind.SUPPORT_RESISTANCE},
    "fibonacci": {Kind.FIBONACCI},
    "orb": {Kind.OPENING_RANGE_BREAKOUT},
    "volume": {Kind.VOLUME_SPIKE},
}
# Patterns that depend on the state of the market *before* them (trend, prior swings)
# are only reported after a warm-up, so a shifting window cannot relabel them.
_CONTEXT_KINDS = {Kind.BOS, Kind.CHOCH, Kind.ORDER_BLOCK}
#: Built from the whole analysed window (S/R clusters every swing in it; Fibonacci uses the
#: latest leg), so they are NOT covered by the no-look-ahead guarantee and must not be
#: shown as "known at" a past bar, e.g. in replay.
WINDOW_DEPENDENT_KINDS = frozenset({Kind.SUPPORT_RESISTANCE, Kind.FIBONACCI})


@dataclass
class IndicatorSpec:
    type: str  # sma | ema | rsi | macd | atr | rvol
    period: int | None = None

    @property
    def key(self) -> str:
        return f"{self.type}:{self.period}" if self.period else self.type


def parse_indicator(s: str) -> IndicatorSpec:
    t, _, p = s.partition(":")
    t = t.strip().lower()
    if t not in {"sma", "ema", "rsi", "macd", "atr", "rvol"}:
        raise ValueError(f"unknown indicator {t!r}")
    if t == "macd":
        return IndicatorSpec("macd")
    period = int(p) if p else {"sma": 20, "ema": 20, "rsi": 14, "atr": 14, "rvol": 20}[t]
    if not 1 <= period <= 500:
        raise ValueError("indicator period must be 1..500")
    return IndicatorSpec(t, period)


@dataclass
class Analysis:
    symbol: str
    timeframe: str
    engine_version: str
    params: dict[str, Any]
    modules: list[str]
    bars_used: int
    first_bar: datetime | None
    last_closed_bar: datetime | None
    indicators: dict[str, dict[str, list[float | None]]]
    times: list[datetime]
    detections: list[Detection]
    notes: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER


def analyze(candles: list[Candle], *, symbol: str, timeframe: Timeframe, asset_class: str,
            modules: list[str] | None = None, indicators: list[IndicatorSpec] | None = None,
            params: dict[str, Any] | None = None) -> Analysis:
    p = {**DEFAULT_PARAMS, **(params or {})}
    mods = list(modules if modules is not None else DEFAULT_MODULES)
    unknown = set(mods) - set(MODULES)
    if unknown:
        raise ValueError(f"unknown modules: {sorted(unknown)}")
    b = Bars.from_candles(candles, timeframe)
    notes = []
    dropped = len(candles) - len(b)
    if dropped:
        notes.append(f"{dropped} unfinished bar(s) excluded: analysis uses closed bars only.")
    h, lo, c = b.f("high"), b.f("low"), b.f("close")
    atr = ind.atr(h, lo, c, p["atr_period"])
    has_volume = len(b) > 0 and all(v is not None for v in b.volume)
    vol = [float(v) for v in b.volume] if has_volume else []  # type: ignore[arg-type]

    out_ind: dict[str, dict[str, list[float | None]]] = {}
    for spec in indicators or []:
        if spec.type == "sma":
            out_ind[spec.key] = {"value": ind.sma(c, spec.period or 20)}
        elif spec.type == "ema":
            out_ind[spec.key] = {"value": ind.ema(c, spec.period or 20)}
        elif spec.type == "rsi":
            out_ind[spec.key] = {"value": ind.rsi(c, spec.period or 14)}
        elif spec.type == "macd":
            line, sig, hist = ind.macd(c)
            out_ind[spec.key] = {"macd": line, "signal": sig, "histogram": hist}
        elif spec.type == "atr":
            out_ind[spec.key] = {"value": ind.atr(h, lo, c, spec.period or 14)}
        elif spec.type == "rvol":
            if has_volume:
                out_ind[spec.key] = {"value": ind.relative_volume(vol, spec.period or 20)}
            else:
                notes.append("Relative volume unavailable: the source reports no volume.")

    dets: list[Detection] = []
    swings = find_swings(b, p["left"], p["right"]) if len(b) else []
    if "swings" in mods:
        dets += swing_detections(b, swings, symbol, p)
    if mods and {"structure", "order_blocks", "liquidity_sweeps"} & set(mods):
        dets += structure(b, swings, symbol, p)
    if "fvg" in mods:
        dets += fair_value_gaps(b, atr, symbol, p)
    if "equal_levels" in mods:
        dets += equal_levels(b, swings, atr, symbol, p)
    if "support_resistance" in mods:
        dets += support_resistance(b, swings, atr, symbol, p)
    if "fibonacci" in mods:
        dets += fibonacci(b, swings, atr, symbol, p)
    if "orb" in mods:
        if timeframe.duration.total_seconds() > p["orb_minutes"] * 60:
            notes.append(f"Opening-range breakouts need a timeframe of {p['orb_minutes']}m or "
                         "less.")
        dets += opening_range_breakouts(b, asset_class, symbol, p)
    if "volume" in mods:
        if has_volume:
            dets += volume_spikes(b, ind.relative_volume(vol, p["vol_lookback"]), symbol, p)
        else:
            notes.append("Volume spikes unavailable: the source reports no volume.")

    wanted = set().union(*(MODULE_KINDS[m] for m in mods)) if mods else set()
    warm = b.ts[min(p["warmup_bars"], len(b) - 1)] if len(b) else None
    kept = []
    for d in dets:
        if d.kind not in wanted:
            continue
        if d.kind in _CONTEXT_KINDS and warm is not None and d.formed_at < warm:
            continue
        kept.append(d)
    if len(b) and warm is not None:
        notes.append(f"Structure-dependent patterns start after a {p['warmup_bars']}-bar warm-up "
                     "so earlier context cannot change their labels.")
    kept.sort(key=lambda d: (d.detected_at, d.kind.value, d.id))
    return Analysis(symbol=symbol, timeframe=timeframe.value, engine_version=ENGINE_VERSION,
                    params=p, modules=mods, bars_used=len(b),
                    first_bar=b.ts[0] if len(b) else None,
                    last_closed_bar=b.ts[-1] if len(b) else None,
                    indicators=out_ind, times=b.ts, detections=kept, notes=notes)
