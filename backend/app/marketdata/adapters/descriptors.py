"""Declarations of every market-data adapter: what it covers, what it costs, what it needs.

Milestone 2 declares adapters; Milestone 3 implements the free ones against real APIs.
Coverage reflects a **US-resident** account on the **free tier** (owner's decision).
"""

from app.domain import AssetClass as A
from app.domain import FeedClass as F
from app.marketdata.base import AssetCoverage as Cov
from app.marketdata.base import Capability as C
from app.marketdata.base import CostTier, ProviderDescriptor

OANDA = ProviderDescriptor(
    id="oanda", name="OANDA v20", website="https://developer.oanda.com",
    cost_tier=CostTier.FREE,
    coverage=[Cov(asset_class=A.FOREX, feed_classes=[F.REALTIME, F.HISTORICAL],
                  note="US accounts: spot FX only (no CFD indices/commodities)")],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK],
    credential_settings=["TV_OANDA_API_TOKEN"], implemented_in="M3",
    terms_note="Free with an OANDA practice account; personal use.",
)

ALPACA = ProviderDescriptor(
    id="alpaca", name="Alpaca Market Data (Basic)", website="https://alpaca.markets/data",
    cost_tier=CostTier.FREE,
    coverage=[
        Cov(asset_class=A.STOCK, feed_classes=[F.REALTIME, F.DELAYED, F.HISTORICAL],
            delay_seconds=900,
            note="Real-time = IEX venue only (~2-3% of volume); full-market SIP is 15 min delayed"),
        Cov(asset_class=A.ETF, feed_classes=[F.REALTIME, F.DELAYED, F.HISTORICAL],
            delay_seconds=900, note="Same as stocks"),
        Cov(asset_class=A.CRYPTO, feed_classes=[F.REALTIME, F.HISTORICAL]),
    ],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK, C.VOLUME, C.NEWS, C.MARKET_STATUS],
    credential_settings=["TV_ALPACA_KEY_ID", "TV_ALPACA_SECRET_KEY"], implemented_in="M3",
    terms_note="Free Basic plan; data for personal, non-redistributed use.",
)

COINBASE = ProviderDescriptor(
    id="coinbase", name="Coinbase Exchange (public)", website="https://docs.cdp.coinbase.com",
    cost_tier=CostTier.FREE,
    coverage=[Cov(asset_class=A.CRYPTO, feed_classes=[F.REALTIME, F.HISTORICAL],
                  note="Coinbase venue prices")],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK, C.VOLUME],
    implemented_in="M3", terms_note="Public market data, no key required.",
)

KRAKEN = ProviderDescriptor(
    id="kraken", name="Kraken (public)", website="https://docs.kraken.com",
    cost_tier=CostTier.FREE,
    coverage=[Cov(asset_class=A.CRYPTO, feed_classes=[F.REALTIME, F.HISTORICAL],
                  note="Kraken venue prices")],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK, C.VOLUME],
    implemented_in="M3", terms_note="Public market data, no key required.",
)

FRED = ProviderDescriptor(
    id="fred", name="FRED (St. Louis Fed)", website="https://fred.stlouisfed.org",
    cost_tier=CostTier.FREE,
    coverage=[
        Cov(asset_class=A.INDEX, feed_classes=[F.HISTORICAL],
            note="Daily closes, published with a lag; some series carry vendor licence limits"),
    ],
    capabilities=[C.MACRO_SERIES, C.ECONOMIC_CALENDAR],
    credential_settings=["TV_FRED_API_KEY"], implemented_in="M3",
    terms_note="Free API key; check per-series copyright notes.",
)

EIA = ProviderDescriptor(
    id="eia", name="U.S. EIA Open Data v2", website="https://www.eia.gov/opendata/",
    cost_tier=CostTier.FREE,
    coverage=[Cov(asset_class=A.COMMODITY, feed_classes=[F.HISTORICAL],
                  note="Daily spot benchmarks; weekly storage/inventory reports")],
    capabilities=[C.MACRO_SERIES],
    credential_settings=["TV_EIA_API_KEY"], implemented_in="M5",
    terms_note="Free API key; US government data.",
)

FINNHUB = ProviderDescriptor(
    id="finnhub", name="Finnhub (free)", website="https://finnhub.io",
    cost_tier=CostTier.FREE, coverage=[],
    capabilities=[C.NEWS],
    credential_settings=["TV_FINNHUB_API_KEY"], implemented_in="M5",
    terms_note="Free tier, 60 requests/minute; headlines linked, not republished.",
)

MASSIVE = ProviderDescriptor(
    id="massive", name="Massive (formerly Polygon.io)", website="https://massive.com",
    cost_tier=CostTier.PAID,
    coverage=[
        Cov(asset_class=A.STOCK, feed_classes=[F.REALTIME, F.DELAYED, F.HISTORICAL],
            delay_seconds=900, note="Starter = 15 min delayed; Advanced = real-time"),
        Cov(asset_class=A.ETF, feed_classes=[F.REALTIME, F.DELAYED, F.HISTORICAL],
            delay_seconds=900),
        Cov(asset_class=A.INDEX, feed_classes=[F.REALTIME, F.DELAYED, F.HISTORICAL],
            delay_seconds=900, note="Indices plan"),
    ],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK, C.VOLUME, C.NEWS, C.MARKET_STATUS],
    credential_settings=["TV_MASSIVE_API_KEY"], implemented_in="on approval",
    terms_note="Paid. Not enabled without owner approval.",
)

DATABENTO = ProviderDescriptor(
    id="databento", name="Databento (CME Globex)", website="https://databento.com",
    cost_tier=CostTier.PAID,
    coverage=[
        Cov(asset_class=A.FUTURE, feed_classes=[F.REALTIME, F.HISTORICAL],
            note="Licensed CME futures, incl. commodity futures (CL, NG, GC, SI, HG)"),
    ],
    capabilities=[C.CANDLES, C.QUOTES, C.STREAM, C.BID_ASK, C.VOLUME],
    credential_settings=["TV_DATABENTO_API_KEY"], implemented_in="on approval",
    terms_note="Paid subscription. Not enabled without owner approval.",
)

ALL_DESCRIPTORS: tuple[ProviderDescriptor, ...] = (
    OANDA, ALPACA, COINBASE, KRAKEN, FRED, EIA, FINNHUB, MASSIVE, DATABENTO,
)
