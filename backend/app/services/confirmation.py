"""Gathers related-market data and runs the (pure) confirmation engine; audits every run."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain import Timeframe
from app.intel.confirm import Confirmation, RelatedData, confirm
from app.intel.graph import related
from app.intel.stats import Series
from app.marketdata.service import AllSourcesFailed, CandleService, NoSource
from app.persistence.models import ConfirmationRun

HISTORY_BARS = 500


async def fetch_series(candles: CandleService, symbol: str, tf: Timeframe) -> RelatedData:
    try:
        data = await candles.get(symbol, tf, HISTORY_BARS)
    except KeyError:
        return RelatedData(None, note="Unknown instrument.")
    except NoSource as exc:
        return RelatedData(None, note=exc.reason)
    except AllSourcesFailed:
        return RelatedData(None, note="Every source for this market failed.")
    prov = data.provenance
    if data.kind == "line":
        if tf is not Timeframe.D1:
            return RelatedData(None, prov.source, prov.feed_class.value,
                               note=f"Only daily values are available from {prov.source}; "
                                    f"they cannot describe {tf.value} moves.")
        series: Series = [(p.ts, float(p.value)) for p in data.points]
    else:
        series = [(c.ts, float(c.close)) for c in data.candles if c.complete]
    return RelatedData(series, prov.source, prov.feed_class.value)


def to_json(c: Confirmation) -> dict[str, Any]:
    def ev(e: Any) -> dict[str, Any]:
        d = dataclasses.asdict(e)
        if e.stats is not None:
            st = d["stats"]
            for k in ("window_start", "window_end"):
                st[k] = st[k].isoformat() if st[k] else None
        return d
    return {"symbol": c.symbol, "timeframe": c.timeframe, "direction": c.direction,
            "as_of": c.as_of.isoformat(), "state": c.state, "summary": c.summary,
            "evidence": [ev(e) for e in c.evidence], "limitations": c.limitations,
            "params": c.params, "graph_version": c.graph_version,
            "engine_version": c.engine_version, "disclaimer": c.disclaimer}


async def evaluate(candles: CandleService, sm: async_sessionmaker[AsyncSession], *,
                   symbol: str, tf: Timeframe, direction: str, as_of: datetime,
                   instrument_id: int, detection_id: str | None = None) -> dict[str, Any]:
    others = [s for s, _ in related(symbol)]
    sem = asyncio.Semaphore(4)

    async def one(sym: str) -> RelatedData:
        async with sem:
            return await fetch_series(candles, sym, tf)

    primary, *rest = await asyncio.gather(fetch_series(candles, symbol, tf),
                                          *(one(s) for s in others))
    result = await asyncio.to_thread(
        confirm, symbol=symbol, timeframe=tf.value, step=tf.duration, direction=direction,
        as_of=as_of, primary=primary.series, related_data=dict(zip(others, rest, strict=True)))
    out = to_json(result)
    async with sm() as db:
        run = ConfirmationRun(instrument_id=instrument_id, detection_id=detection_id,
                              timeframe=tf.value, direction=direction, as_of=as_of,
                              state=result.state, result=out,
                              engine_version=result.engine_version,
                              graph_version=result.graph_version)
        db.add(run)
        await db.commit()
        await db.refresh(run)
        out["run_id"] = run.id
        out["created_at"] = run.created_at.isoformat()
    out["detection_id"] = detection_id
    return out
