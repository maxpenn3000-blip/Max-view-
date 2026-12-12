"""Answer, honestly, "what data can I get for this instrument right now, and how good is it?"."""

from __future__ import annotations

from pydantic import BaseModel

from app.domain import AssetClass, FeedClass
from app.marketdata.base import AdapterStatus
from app.marketdata.registry import ProviderRegistry

_FEED_RANK = {FeedClass.REALTIME: 0, FeedClass.DELAYED: 1, FeedClass.HISTORICAL: 2,
              FeedClass.SIMULATED: 3}


class SourceOption(BaseModel):
    provider: str
    provider_symbol: str
    status: AdapterStatus
    feed_classes: list[FeedClass]
    note: str | None = None


class InstrumentCoverage(BaseModel):
    sources: list[SourceOption]
    best_feed_when_ready: FeedClass | None
    available_now: bool
    summary: str


def coverage_for(asset_class: AssetClass, providers: dict[str, str],
                 proxies: list[str], registry: ProviderRegistry) -> InstrumentCoverage:
    sources: list[SourceOption] = []
    for pid, psym in sorted(providers.items()):
        if pid not in registry:
            continue
        st = registry.get(pid)
        cov = next((c for c in st.descriptor.coverage if c.asset_class == asset_class), None)
        feeds = sorted(cov.feed_classes, key=_FEED_RANK.__getitem__) if cov else []
        sources.append(SourceOption(provider=pid, provider_symbol=psym, status=st.status,
                                    feed_classes=feeds, note=cov.note if cov else None))

    usable = [s for s in sources if s.status is not AdapterStatus.DISABLED_PAID and s.feed_classes]
    best = min((s.feed_classes[0] for s in usable), key=_FEED_RANK.__getitem__, default=None)
    available_now = any(s.status is AdapterStatus.READY for s in sources)

    if available_now:
        summary = "Data available"
    elif usable:
        pending = sorted({s.status.value for s in usable})
        summary = f"Free source declared ({', '.join(pending)})"
    elif sources:
        summary = "Paid source only (not enabled)"
    else:
        summary = "No source"
    if proxies and not usable:
        summary += f"; proxy: {', '.join(proxies)}"
    return InstrumentCoverage(sources=sources, best_feed_when_ready=best,
                              available_now=available_now, summary=summary)
