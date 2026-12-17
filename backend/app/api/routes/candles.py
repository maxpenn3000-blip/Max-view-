from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.api.deps import require_owner
from app.domain import Timeframe
from app.marketdata.service import MAX_LIMIT, AllSourcesFailed, CandleService, NoSource

router = APIRouter(prefix="/api", tags=["candles"], dependencies=[Depends(require_owner)])


def get_candle_service(request: Request) -> CandleService:
    return request.app.state.candles


@router.get("/candles", response_model=None)
async def candles(symbol: str = Query(max_length=32), tf: Timeframe = Timeframe.M15,
                  limit: int = Query(default=500, ge=1, le=MAX_LIMIT),
                  svc: CandleService = Depends(get_candle_service)
                  ) -> dict[str, Any] | JSONResponse:
    try:
        data = await svc.get(symbol, tf, limit)
    except KeyError:
        raise HTTPException(404, f"unknown instrument {symbol!r}") from None
    except NoSource as exc:
        # Not an error: the honest answer is "no data", plus where the user can look instead.
        return {"symbol": symbol, "timeframe": tf.value, "kind": "unavailable",
                "reason": exc.reason, "mapped_sources": exc.mapped, "proxies": exc.proxies,
                "candles": [], "points": []}
    except AllSourcesFailed as exc:
        return JSONResponse(status_code=502, content={
            "detail": "All data sources failed; no data shown rather than a guess.",
            "attempts": exc.attempts})
    return data.to_json()
