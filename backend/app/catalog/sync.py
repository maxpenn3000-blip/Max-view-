"""Idempotently upsert the seed catalog into the database: ``python -m app.catalog.sync``."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.seed import SEED, SeedInstrument
from app.core.config import get_settings
from app.persistence.db import make_engine, make_sessionmaker
from app.persistence.models import Instrument, ProviderSymbol


async def sync_catalog(session: AsyncSession, seed: tuple[SeedInstrument, ...] = SEED) -> int:
    existing = {i.symbol: i for i in (await session.scalars(select(Instrument))).all()}
    for s in seed:
        inst = existing.get(s.symbol) or Instrument(symbol=s.symbol)
        inst.name, inst.asset_class, inst.currency = s.name, s.asset_class.value, s.currency
        inst.exchange, inst.sector, inst.note = s.exchange, s.sector, s.note
        inst.proxies, inst.active = list(s.proxies), True
        current = {p.provider: p for p in inst.provider_symbols}
        for pid, psym in s.providers.items():
            if pid in current:
                current[pid].provider_symbol = psym
            else:
                inst.provider_symbols.append(ProviderSymbol(provider=pid, provider_symbol=psym))
        for pid in set(current) - set(s.providers):
            inst.provider_symbols.remove(current[pid])
        session.add(inst)
    await session.commit()
    return len(seed)


async def _main() -> None:
    engine = make_engine(get_settings().database_url)
    async with make_sessionmaker(engine)() as session:
        n = await sync_catalog(session)
    await engine.dispose()
    print(f"catalog synced: {n} instruments")


if __name__ == "__main__":
    asyncio.run(_main())
