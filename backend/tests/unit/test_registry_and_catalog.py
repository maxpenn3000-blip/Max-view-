from collections import Counter

from app.catalog.coverage import coverage_for
from app.catalog.seed import SEED
from app.domain import AssetClass, FeedClass
from app.marketdata.adapters.descriptors import ALL_DESCRIPTORS, EIA, OANDA
from app.marketdata.base import AdapterStatus, CostTier
from app.marketdata.registry import ProviderRegistry, resolve_status


def test_paid_providers_disabled_without_approval_even_with_key():
    reg = ProviderRegistry(secrets={"TV_MASSIVE_API_KEY": "k", "TV_DATABENTO_API_KEY": "k"})
    for st in reg.all():
        if st.descriptor.cost_tier is CostTier.PAID:
            assert st.status is AdapterStatus.DISABLED_PAID


def test_status_precedence():
    assert resolve_status(EIA, {"TV_EIA_API_KEY": "k"}, frozenset()).status \
        is AdapterStatus.NOT_IMPLEMENTED
    assert resolve_status(OANDA, {}, frozenset()).status is AdapterStatus.NEEDS_CREDENTIALS
    partial = {"TV_OANDA_API_TOKEN": "t"}  # account id also required
    assert resolve_status(OANDA, partial, frozenset()).status is AdapterStatus.NEEDS_CREDENTIALS
    ready = resolve_status(OANDA, partial | {"TV_OANDA_ACCOUNT_ID": "a"}, frozenset())
    assert ready.status is AdapterStatus.READY


def test_exactly_the_free_m3_adapters_are_implemented():
    implemented = {d.id for d in ALL_DESCRIPTORS if d.implemented}
    assert implemented == {"oanda", "alpaca", "coinbase", "kraken", "fred"}
    assert all(d.cost_tier is CostTier.FREE for d in ALL_DESCRIPTORS if d.implemented)


def test_keyless_crypto_adapters_are_ready_without_configuration():
    reg = ProviderRegistry()
    assert reg.get("coinbase").status is AdapterStatus.READY
    assert reg.get("kraken").status is AdapterStatus.READY


def test_every_asset_class_is_first_class():
    counts = Counter(s.asset_class for s in SEED)
    assert set(counts) == set(AssetClass)
    assert all(n >= 5 for n in counts.values()), counts


def test_every_asset_class_has_a_declared_source_or_proxy():
    reg = ProviderRegistry()
    for ac in AssetClass:
        covered = any(
            s.asset_class == ac and (s.proxies or any(p in reg for p in s.providers))
            for s in SEED
        )
        assert covered, ac


def test_catalog_integrity():
    symbols = [s.symbol for s in SEED]
    assert len(symbols) == len(set(symbols))
    pairs = [(p, ps) for s in SEED for p, ps in s.providers.items()]
    assert len(pairs) == len(set(pairs)), "two instruments share one provider feed"
    known = {d.id for d in ALL_DESCRIPTORS}
    assert {p for p, _ in pairs} <= known
    for s in SEED:
        assert set(s.proxies) <= set(symbols), s.symbol
        assert s.symbol not in s.proxies


def test_futures_are_honest_about_paid_only_data():
    es = next(s for s in SEED if s.symbol == "ES1!")
    cov = coverage_for(es.asset_class, es.providers, list(es.proxies), ProviderRegistry())
    assert not cov.available_now
    assert cov.best_feed_when_ready is None  # paid source excluded until approved
    assert "Paid source only" in cov.summary and "SPY" in cov.summary


def test_forex_coverage_declares_realtime_from_free_source():
    eu = next(s for s in SEED if s.symbol == "EUR/USD")
    cov = coverage_for(eu.asset_class, eu.providers, [], ProviderRegistry())
    assert cov.best_feed_when_ready is FeedClass.REALTIME
    assert not cov.available_now  # implemented, but needs the owner's free OANDA key
    assert cov.sources[0].status is AdapterStatus.NEEDS_CREDENTIALS


def test_us_oanda_coverage_is_fx_only():
    assert OANDA.asset_classes() == {AssetClass.FOREX}
