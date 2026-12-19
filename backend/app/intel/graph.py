"""Relationship graph: which markets are expected to move with (or against) which, and why.

Reviewable, versioned data. Every edge is a *hypothesis*: the confirmation engine only uses
an edge when the measured correlation of returns currently agrees with its expected sign.

Independence groups: instruments that are the same underlying exposure (a future, its ETF,
its spot price, the index and its tracker) share a group. A market can never confirm
another market from its own group, so UNG cannot confirm NG futures (it holds them).
"""

from __future__ import annotations

from dataclasses import dataclass

GRAPH_VERSION = "rel-1.0.0"


@dataclass(frozen=True)
class Edge:
    a: str
    b: str
    sign: int  # +1: expected to move together; -1: expected to move opposite
    mechanism: str
    overlap: str | None = None  # partial overlap that weakens independence (e.g. constituent)


# Same exposure → same group. Anything not listed is its own group.
GROUPS: dict[str, str] = {
    # equity indices and their trackers / futures
    "SPX": "us_large_cap", "SPY": "us_large_cap", "ES1!": "us_large_cap",
    "NDX": "us_tech_100", "QQQ": "us_tech_100", "NQ1!": "us_tech_100",
    "DJI": "us_dow", "DIA": "us_dow", "YM1!": "us_dow",
    "RUT": "us_small_cap", "IWM": "us_small_cap", "RTY1!": "us_small_cap",
    # energy
    "WTI": "wti_crude", "CL1!": "wti_crude", "USO": "wti_crude",
    "NATGAS": "us_natgas", "NG1!": "us_natgas", "UNG": "us_natgas",
    # metals
    "GOLD": "gold", "GC1!": "gold", "GLD": "gold",
    "SILVER": "silver", "SI1!": "silver", "SLV": "silver",
    "COPPER": "copper", "HG1!": "copper", "CPER": "copper",
    # rates and the dollar
    "US10Y": "ust_10y", "ZN1!": "ust_10y", "TLT": "ust_long",
    "USD-BROAD": "usd_index", "UUP": "usd_index",
    "EUR/USD": "eurusd", "6E1!": "eurusd",
}


def group(symbol: str) -> str:
    return GROUPS.get(symbol, symbol)


def _e(a: str, b: str, sign: int, mechanism: str, overlap: str | None = None) -> Edge:
    return Edge(a, b, sign, mechanism, overlap)


EDGES: tuple[Edge, ...] = (
    # --- crypto: common risk/liquidity factor
    _e("BTC/USD", "ETH/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("BTC/USD", "SOL/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("BTC/USD", "XRP/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("BTC/USD", "LTC/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("ETH/USD", "SOL/USD", +1, "Smart-contract platforms trade on the same flows"),
    _e("ETH/USD", "XRP/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("ETH/USD", "LTC/USD", +1, "Crypto majors share a common liquidity and risk-appetite factor"),
    _e("BTC/USD", "QQQ", +1, "Both respond to global risk appetite and liquidity"),
    _e("ETH/USD", "QQQ", +1, "Both respond to global risk appetite and liquidity"),
    # --- the dollar and FX
    _e("USD-BROAD", "EUR/USD", -1, "EUR/USD is quoted against the dollar"),
    _e("USD-BROAD", "GBP/USD", -1, "GBP/USD is quoted against the dollar"),
    _e("USD-BROAD", "AUD/USD", -1, "AUD/USD is quoted against the dollar"),
    _e("USD-BROAD", "NZD/USD", -1, "NZD/USD is quoted against the dollar"),
    _e("USD-BROAD", "USD/JPY", +1, "USD is the base currency of USD/JPY"),
    _e("USD-BROAD", "USD/CAD", +1, "USD is the base currency of USD/CAD"),
    _e("USD-BROAD", "USD/CHF", +1, "USD is the base currency of USD/CHF"),
    _e("EUR/USD", "GBP/USD", +1, "European currencies share the dollar leg and European growth"),
    _e("EUR/USD", "USD/CHF", -1, "CHF tracks EUR closely; both legs share the dollar"),
    _e("AUD/USD", "NZD/USD", +1, "Commodity currencies with linked economies"),
    _e("AUD/USD", "CPER", +1, "Australia's exports tie AUD to industrial-metal demand"),
    # --- gold and metals
    _e("GLD", "USD-BROAD", -1, "Gold is priced in dollars; a stronger USD tends to weigh on it"),
    _e("GLD", "SLV", +1, "Precious metals share monetary and safe-haven demand"),
    _e("GLD", "US10Y", -1, "Higher yields raise the opportunity cost of holding gold"),
    _e("GLD", "EUR/USD", +1, "Both move inversely to the dollar"),
    # --- energy
    _e("USO", "XLE", +1, "Energy-sector earnings depend on crude prices"),
    _e("USO", "XOP", +1, "E&P producers' revenue depends on crude prices"),
    _e("USO", "XOM", +1, "Integrated oil major's earnings depend on crude prices"),
    _e("USO", "USD/CAD", -1, "Canada exports crude; higher oil supports CAD (lower USD/CAD)"),
    _e("USO", "JETS", -1, "Jet fuel is a major airline cost"),
    _e("USO", "DAL", -1, "Jet fuel is a major airline cost"),
    _e("USO", "UAL", -1, "Jet fuel is a major airline cost"),
    _e("USO", "IYT", -1, "Diesel is a major transport cost"),
    _e("UNG", "EQT", +1, "Gas producers' revenue depends on natural gas prices"),
    _e("UNG", "RRC", +1, "Gas producers' revenue depends on natural gas prices"),
    _e("UNG", "AR", +1, "Gas producers' revenue depends on natural gas prices"),
    _e("XLE", "XOM", +1, "XOM is the largest XLE holding", overlap="XOM is a constituent of XLE"),
    _e("DAL", "UAL", +1, "Airlines share fuel, demand and labour drivers"),
    _e("JETS", "DAL", +1, "Airline ETF", overlap="DAL is a constituent of JETS"),
    _e("JETS", "UAL", +1, "Airline ETF", overlap="UAL is a constituent of JETS"),
    # --- rates
    _e("US10Y", "XLF", +1, "A steeper/higher curve supports bank net interest margins"),
    _e("US2Y", "KRE", +1, "Regional banks' margins track short rates"),
    _e("US10Y", "QQQ", -1, "Higher discount rates weigh on long-duration growth equities"),
    _e("US10Y", "TLT", -1, "Bond prices move inversely to yields"),
    _e("US2Y", "US10Y", +1, "Yields across the curve share policy expectations"),
    _e("US10Y", "USD/JPY", +1, "US-Japan rate differential drives USD/JPY"),
    # --- equities
    _e("SPY", "QQQ", +1, "Broad market and large-cap tech share the equity risk factor"),
    _e("SPY", "IWM", +1, "Large and small caps share the equity risk factor"),
    _e("SPY", "DIA", +1, "Overlapping US large-cap exposure"),
    _e("SPY", "VIX", -1, "Implied volatility rises when equities fall"),
    _e("QQQ", "AAPL", +1, "Mega-cap tech", overlap="AAPL is a constituent of QQQ"),
    _e("QQQ", "MSFT", +1, "Mega-cap tech", overlap="MSFT is a constituent of QQQ"),
    _e("QQQ", "NVDA", +1, "Mega-cap tech", overlap="NVDA is a constituent of QQQ"),
    _e("QQQ", "AMZN", +1, "Mega-cap tech", overlap="AMZN is a constituent of QQQ"),
    _e("AAPL", "MSFT", +1, "Mega-cap tech share the same factor exposures"),
    _e("XLF", "JPM", +1, "Largest US bank", overlap="JPM is a constituent of XLF"),
    _e("XLF", "KRE", +1, "Banks share rate and credit drivers"),
)


def related(symbol: str) -> list[tuple[str, Edge]]:
    """(other market, edge) for every edge touching `symbol`, excluding same-group markets.
    A symbol in a group (e.g. SPY) inherits the edges of its group's members (SPX, ES1!)."""
    g = group(symbol)
    out: list[tuple[str, Edge]] = []
    seen: set[str] = set()
    for e in EDGES:
        for me, other in ((e.a, e.b), (e.b, e.a)):
            if group(me) == g and group(other) != g and other not in seen:
                seen.add(other)
                out.append((other, e))
    return out
