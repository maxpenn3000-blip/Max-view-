"""Seed instrument catalog: every asset class gets the same first-class treatment.

Metadata only (names, venues, provider symbols). No prices are stored here.
``proxies`` are *other instruments* that track this one; the UI labels them as proxies.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.domain import AssetClass as A


@dataclass(frozen=True)
class SeedInstrument:
    symbol: str
    name: str
    asset_class: A
    currency: str = "USD"
    exchange: str | None = None
    sector: str | None = None
    providers: dict[str, str] = field(default_factory=dict)  # provider id -> provider symbol
    proxies: tuple[str, ...] = ()
    note: str | None = None


def _fx(base: str, quote: str, name: str) -> SeedInstrument:
    return SeedInstrument(f"{base}/{quote}", name, A.FOREX, currency=quote, exchange="OTC",
                          providers={"oanda": f"{base}_{quote}"})


def _eq(sym: str, name: str, sector: str, ac: A = A.STOCK, ex: str = "NASDAQ") -> SeedInstrument:
    return SeedInstrument(sym, name, ac, exchange=ex, sector=sector,
                          providers={"alpaca": sym, "massive": sym})


def _etf(sym: str, name: str, sector: str, ex: str = "NYSE Arca") -> SeedInstrument:
    return _eq(sym, name, sector, A.ETF, ex)


def _fut(root: str, name: str, sector: str, ex: str, proxies: tuple[str, ...]) -> SeedInstrument:
    return SeedInstrument(f"{root}1!", f"{name} (front month)", A.FUTURE, exchange=ex,
                          sector=sector, providers={"databento": f"{root}.c.0"}, proxies=proxies)


def _crypto(base: str, name: str) -> SeedInstrument:
    kraken_base = "XBT" if base == "BTC" else base
    return SeedInstrument(f"{base}/USD", name, A.CRYPTO, exchange="multi-venue", sector="Crypto",
                          providers={"coinbase": f"{base}-USD", "kraken": f"{kraken_base}/USD",
                                     "alpaca": f"{base}/USD"})


SEED: tuple[SeedInstrument, ...] = (
    # Forex
    _fx("EUR", "USD", "Euro / US Dollar"),
    _fx("GBP", "USD", "British Pound / US Dollar"),
    _fx("USD", "JPY", "US Dollar / Japanese Yen"),
    _fx("AUD", "USD", "Australian Dollar / US Dollar"),
    _fx("USD", "CAD", "US Dollar / Canadian Dollar"),
    _fx("USD", "CHF", "US Dollar / Swiss Franc"),
    _fx("NZD", "USD", "New Zealand Dollar / US Dollar"),
    _fx("EUR", "GBP", "Euro / British Pound"),
    # Stocks
    _eq("AAPL", "Apple Inc.", "Technology"),
    _eq("MSFT", "Microsoft Corp.", "Technology"),
    _eq("NVDA", "NVIDIA Corp.", "Technology"),
    _eq("AMZN", "Amazon.com Inc.", "Consumer Discretionary"),
    _eq("JPM", "JPMorgan Chase & Co.", "Financials", ex="NYSE"),
    _eq("XOM", "Exxon Mobil Corp.", "Energy", ex="NYSE"),
    _eq("EQT", "EQT Corp. (natural gas producer)", "Energy", ex="NYSE"),
    _eq("RRC", "Range Resources (natural gas producer)", "Energy", ex="NYSE"),
    _eq("AR", "Antero Resources (natural gas producer)", "Energy", ex="NYSE"),
    _eq("DAL", "Delta Air Lines", "Industrials", ex="NYSE"),
    _eq("UAL", "United Airlines Holdings", "Industrials"),
    # ETFs
    _etf("SPY", "SPDR S&P 500 ETF", "Broad Market"),
    _etf("QQQ", "Invesco QQQ (Nasdaq-100)", "Broad Market", ex="NASDAQ"),
    _etf("DIA", "SPDR Dow Jones Industrial Average ETF", "Broad Market"),
    _etf("IWM", "iShares Russell 2000 ETF", "Broad Market"),
    _etf("XLE", "Energy Select Sector SPDR", "Energy"),
    _etf("XOP", "SPDR S&P Oil & Gas E&P", "Energy"),
    _etf("XLF", "Financial Select Sector SPDR", "Financials"),
    _etf("KRE", "SPDR S&P Regional Banking", "Financials"),
    _etf("GLD", "SPDR Gold Shares", "Commodities"),
    _etf("SLV", "iShares Silver Trust", "Commodities"),
    _etf("USO", "United States Oil Fund", "Commodities"),
    _etf("UNG", "United States Natural Gas Fund", "Commodities"),
    _etf("CPER", "United States Copper Index Fund", "Commodities"),
    _etf("JETS", "U.S. Global Jets ETF", "Industrials"),
    _etf("IYT", "iShares U.S. Transportation", "Industrials", ex="CBOE"),
    _etf("UUP", "Invesco DB US Dollar Index Bullish", "Currencies"),
    _etf("TLT", "iShares 20+ Year Treasury Bond", "Rates", ex="NASDAQ"),
    # Futures (real prices require the paid Databento adapter; proxies shown meanwhile)
    _fut("ES", "E-mini S&P 500", "Equity Index", "CME", ("SPY",)),
    _fut("NQ", "E-mini Nasdaq-100", "Equity Index", "CME", ("QQQ",)),
    _fut("YM", "E-mini Dow", "Equity Index", "CBOT", ("DIA",)),
    _fut("RTY", "E-mini Russell 2000", "Equity Index", "CME", ("IWM",)),
    _fut("CL", "WTI Crude Oil", "Energy", "NYMEX", ("USO",)),
    _fut("NG", "Henry Hub Natural Gas", "Energy", "NYMEX", ("UNG",)),
    _fut("GC", "Gold", "Metals", "COMEX", ("GLD",)),
    _fut("SI", "Silver", "Metals", "COMEX", ("SLV",)),
    _fut("HG", "Copper", "Metals", "COMEX", ("CPER",)),
    _fut("ZN", "10-Year T-Note", "Rates", "CBOT", ("TLT",)),
    _fut("6E", "Euro FX", "Currencies", "CME", ("EUR/USD",)),
    # Commodities (spot / benchmark prices)
    SeedInstrument("WTI", "WTI Crude Oil spot (Cushing)", A.COMMODITY, sector="Energy",
                   providers={"eia": "PET.RWTC.D"}, proxies=("CL1!", "USO")),
    SeedInstrument("BRENT", "Brent Crude Oil spot", A.COMMODITY, sector="Energy",
                   providers={"eia": "PET.RBRTE.D"}),
    SeedInstrument("NATGAS", "Henry Hub Natural Gas spot", A.COMMODITY, sector="Energy",
                   providers={"eia": "NG.RNGWHHD.D"}, proxies=("NG1!", "UNG")),
    SeedInstrument("GOLD", "Gold", A.COMMODITY, sector="Metals",
                   proxies=("GC1!", "GLD"),
                   note="No free spot gold source for US users; futures and ETF shown as proxies"),
    SeedInstrument("SILVER", "Silver", A.COMMODITY, sector="Metals",
                   proxies=("SI1!", "SLV")),
    SeedInstrument("COPPER", "Copper", A.COMMODITY, sector="Metals",
                   proxies=("HG1!", "CPER")),
    # Indices
    SeedInstrument("SPX", "S&P 500 Index", A.INDEX, sector="Equity Index",
                   providers={"fred": "SP500", "massive": "I:SPX"}, proxies=("SPY",)),
    SeedInstrument("NDX", "Nasdaq-100 Index", A.INDEX, sector="Equity Index",
                   providers={"fred": "NASDAQ100", "massive": "I:NDX"}, proxies=("QQQ",)),
    SeedInstrument("DJI", "Dow Jones Industrial Average", A.INDEX, sector="Equity Index",
                   providers={"fred": "DJIA", "massive": "I:DJI"}, proxies=("DIA",)),
    SeedInstrument("RUT", "Russell 2000 Index", A.INDEX, sector="Equity Index",
                   providers={"massive": "I:RUT"}, proxies=("IWM",)),
    SeedInstrument("VIX", "CBOE Volatility Index", A.INDEX, sector="Volatility",
                   providers={"fred": "VIXCLS", "massive": "I:VIX"}),
    SeedInstrument("USD-BROAD", "Nominal Broad U.S. Dollar Index (Fed)", A.INDEX,
                   sector="Currencies", providers={"fred": "DTWEXBGS"}, proxies=("UUP",),
                   note="Fed trade-weighted index; not the ICE DXY (DXY is licensed)"),
    SeedInstrument("US10Y", "US 10-Year Treasury Yield", A.INDEX, currency="%", sector="Rates",
                   providers={"fred": "DGS10"}),
    SeedInstrument("US2Y", "US 2-Year Treasury Yield", A.INDEX, currency="%", sector="Rates",
                   providers={"fred": "DGS2"}),
    # Crypto
    _crypto("BTC", "Bitcoin"),
    _crypto("ETH", "Ethereum"),
    _crypto("SOL", "Solana"),
    _crypto("XRP", "XRP"),
    _crypto("LTC", "Litecoin"),
)
