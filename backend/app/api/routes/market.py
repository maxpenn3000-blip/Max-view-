from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_registry, require_owner
from app.catalog.coverage import coverage_for
from app.domain import AssetClass
from app.marketdata.registry import ProviderRegistry
from app.persistence.models import Instrument

router = APIRouter(prefix="/api", tags=["market"], dependencies=[Depends(require_owner)])


@router.get("/providers")
async def providers(registry: ProviderRegistry = Depends(get_registry)) -> list[dict[str, Any]]:
    out = []
    for st in registry.all():
        d = st.descriptor
        out.append({
            "id": d.id, "name": d.name, "website": d.website, "cost_tier": d.cost_tier,
            "status": st.status, "credentials_configured": st.credentials_configured,
            "credential_settings": d.credential_settings,  # names only, never values
            "implemented_in": d.implemented_in, "capabilities": d.capabilities,
            "coverage": [c.model_dump() for c in d.coverage], "terms_note": d.terms_note,
        })
    return out


def _serialize(inst: Instrument, registry: ProviderRegistry) -> dict[str, Any]:
    providers = {p.provider: p.provider_symbol for p in inst.provider_symbols}
    cov = coverage_for(AssetClass(inst.asset_class), providers, inst.proxies, registry)
    return {"symbol": inst.symbol, "name": inst.name, "asset_class": inst.asset_class,
            "currency": inst.currency, "exchange": inst.exchange, "sector": inst.sector,
            "proxies": inst.proxies, "note": inst.note, "coverage": cov.model_dump()}


@router.get("/instruments")
async def instruments(asset_class: AssetClass | None = None,
                      q: str | None = Query(default=None, max_length=50),
                      db: AsyncSession = Depends(get_db),
                      registry: ProviderRegistry = Depends(get_registry)) -> list[dict[str, Any]]:
    stmt = select(Instrument).where(Instrument.active.is_(True))
    if asset_class:
        stmt = stmt.where(Instrument.asset_class == asset_class.value)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Instrument.symbol.ilike(like), Instrument.name.ilike(like)))
    rows = (await db.scalars(stmt.order_by(Instrument.asset_class, Instrument.symbol))).all()
    return [_serialize(i, registry) for i in rows]


@router.get("/instruments/{symbol:path}")
async def instrument(symbol: str, db: AsyncSession = Depends(get_db),
                     registry: ProviderRegistry = Depends(get_registry)) -> dict[str, Any]:
    inst = await db.scalar(select(Instrument).where(Instrument.symbol == symbol))
    if not inst:
        raise HTTPException(404, f"unknown instrument {symbol!r}")
    return _serialize(inst, registry)
