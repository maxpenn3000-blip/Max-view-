"""Saved chart layouts (panes, symbols, timeframes, indicators, drawings)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_owner
from app.domain import Timeframe
from app.persistence.models import AuditLog, ChartLayout, Instrument
from app.ta.engine import DEFAULT_MODULES, MODULES

router = APIRouter(prefix="/api/layouts", tags=["layouts"], dependencies=[Depends(require_owner)])

GRID_PANES = {"1x1": 1, "1x2": 2, "2x1": 2, "2x2": 4, "1x3": 3, "3x1": 3}


COLOR = r"^#[0-9a-fA-F]{6}$"
DRAWING_POINTS = {"trendline": 2, "ray": 2, "hline": 1, "rect": 2, "fib": 2, "measure": 2}


class IndicatorConf(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["sma", "ema", "rsi", "macd", "atr", "rvol"]
    period: int | None = Field(default=None, ge=1, le=500)
    color: str | None = Field(default=None, pattern=COLOR)


class DrawingPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: int = Field(ge=0)  # bar time, unix seconds (may lie beyond the last bar)
    p: Decimal  # price


class Drawing(BaseModel):
    """A user drawing anchored in time/price, never in pixels, so it survives zoom and reload."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    type: Literal["trendline", "ray", "hline", "rect", "fib", "measure"]
    points: list[DrawingPoint]
    color: str | None = Field(default=None, pattern=COLOR)
    text: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _points(self) -> Drawing:
        if len(self.points) != DRAWING_POINTS[self.type]:
            raise ValueError(f"{self.type} needs {DRAWING_POINTS[self.type]} point(s)")
        return self


class AnalysisConf(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    modules: list[Literal[MODULES]] = Field(  # type: ignore[valid-type]
        default_factory=lambda: list(DEFAULT_MODULES), max_length=len(MODULES))
    show_invalidated: bool = False
    max_per_kind: int = Field(default=3, ge=0, le=100)  # chart shows the latest N per kind; 0 = all


class TradeLevels(BaseModel):
    """Manual Entry / Stop-loss / Take-profit levels on the Tug-of-War track (display only)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    entry: float | None = Field(None, gt=0)
    stop: float | None = Field(None, gt=0)
    target: float | None = Field(None, gt=0)


class PaneConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=32)
    timeframe: Timeframe
    indicators: list[IndicatorConf] = Field(default_factory=list, max_length=12)
    drawings: list[Drawing] = Field(default_factory=list, max_length=500)
    analysis: AnalysisConf = Field(default_factory=AnalysisConf)
    view: Literal["candles", "tug"] = "candles"
    levels: TradeLevels = Field(default_factory=TradeLevels)


class LayoutConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grid: Literal["1x1", "1x2", "2x1", "2x2", "1x3", "3x1"]
    panes: list[PaneConfig]
    sync_crosshair: bool = True
    sync_timeframe: bool = False

    @model_validator(mode="after")
    def _pane_count(self) -> LayoutConfig:
        if len(self.panes) != GRID_PANES[self.grid]:
            raise ValueError(f"grid {self.grid} needs {GRID_PANES[self.grid]} panes")
        return self


class LayoutIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    config: LayoutConfig
    is_default: bool = False


class LayoutOut(LayoutIn):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


def _out(row: ChartLayout) -> LayoutOut:
    return LayoutOut(id=row.id, name=row.name, config=LayoutConfig(**row.config),
                     is_default=row.is_default, created_at=row.created_at,
                     updated_at=row.updated_at)


async def _validate_symbols(db: AsyncSession, cfg: LayoutConfig) -> None:
    wanted = {p.symbol for p in cfg.panes}
    found = set((await db.scalars(select(Instrument.symbol).where(
        Instrument.symbol.in_(wanted)))).all())
    if missing := wanted - found:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"unknown symbols: {sorted(missing)}")


async def _clear_default(db: AsyncSession, keep: uuid.UUID | None = None) -> None:
    stmt = update(ChartLayout).where(ChartLayout.is_default.is_(True))
    if keep:
        stmt = stmt.where(ChartLayout.id != keep)
    await db.execute(stmt.values(is_default=False))


@router.get("", response_model=list[LayoutOut])
async def list_layouts(db: AsyncSession = Depends(get_db)) -> list[LayoutOut]:
    rows = (await db.scalars(select(ChartLayout).order_by(ChartLayout.updated_at.desc()))).all()
    return [_out(r) for r in rows]


@router.post("", response_model=LayoutOut, status_code=status.HTTP_201_CREATED)
async def create_layout(body: LayoutIn, db: AsyncSession = Depends(get_db)) -> LayoutOut:
    await _validate_symbols(db, body.config)
    if body.is_default:
        await _clear_default(db)
    row = ChartLayout(id=uuid.uuid4(), name=body.name, config=body.config.model_dump(mode="json"),
                      is_default=body.is_default)
    db.add(row)
    db.add(AuditLog(actor="owner", action="layout.create", detail={"id": str(row.id)}))
    await db.commit()
    await db.refresh(row)
    return _out(row)


@router.get("/{layout_id}", response_model=LayoutOut)
async def get_layout(layout_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> LayoutOut:
    row = await db.get(ChartLayout, layout_id)
    if not row:
        raise HTTPException(404, "layout not found")
    return _out(row)


@router.put("/{layout_id}", response_model=LayoutOut)
async def update_layout(layout_id: uuid.UUID, body: LayoutIn,
                        db: AsyncSession = Depends(get_db)) -> LayoutOut:
    row = await db.get(ChartLayout, layout_id)
    if not row:
        raise HTTPException(404, "layout not found")
    await _validate_symbols(db, body.config)
    if body.is_default:
        await _clear_default(db, keep=layout_id)
    row.name, row.config, row.is_default = (body.name, body.config.model_dump(mode="json"),
                                            body.is_default)
    await db.commit()
    await db.refresh(row)
    return _out(row)


@router.delete("/{layout_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_layout(layout_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> Response:
    row = await db.get(ChartLayout, layout_id)
    if not row:
        raise HTTPException(404, "layout not found")
    await db.delete(row)
    db.add(AuditLog(actor="owner", action="layout.delete", detail={"id": str(layout_id)}))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
