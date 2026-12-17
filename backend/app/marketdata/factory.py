"""Build the registry and instantiate READY adapters. Credentials stay in here."""

from __future__ import annotations

from app.core.config import Settings
from app.marketdata.adapters.alpaca import AlpacaProvider
from app.marketdata.adapters.coinbase import CoinbaseProvider
from app.marketdata.adapters.fred import FredProvider
from app.marketdata.adapters.kraken import KrakenProvider
from app.marketdata.adapters.oanda import OandaProvider
from app.marketdata.base import AdapterStatus, MarketDataProvider
from app.marketdata.registry import ProviderRegistry


def build_providers(settings: Settings, registry: ProviderRegistry
                    ) -> dict[str, MarketDataProvider]:
    s = settings
    makers = {
        "coinbase": lambda: CoinbaseProvider(),
        "kraken": lambda: KrakenProvider(),
        "oanda": lambda: OandaProvider(s.oanda_api_token.get_secret_value(),
                                       s.oanda_account_id.get_secret_value(),
                                       s.oanda_environment),
        "alpaca": lambda: AlpacaProvider(s.alpaca_key_id.get_secret_value(),
                                         s.alpaca_secret_key.get_secret_value()),
        "fred": lambda: FredProvider(s.fred_api_key.get_secret_value()),
    }
    return {pid: make() for pid, make in makers.items()
            if pid in registry and registry.get(pid).status is AdapterStatus.READY}


_SECRET_FIELDS = {
    "TV_OANDA_API_TOKEN": "oanda_api_token", "TV_OANDA_ACCOUNT_ID": "oanda_account_id",
    "TV_ALPACA_KEY_ID": "alpaca_key_id",
    "TV_ALPACA_SECRET_KEY": "alpaca_secret_key", "TV_FRED_API_KEY": "fred_api_key",
    "TV_EIA_API_KEY": "eia_api_key", "TV_FINNHUB_API_KEY": "finnhub_api_key",
    "TV_MASSIVE_API_KEY": "massive_api_key", "TV_DATABENTO_API_KEY": "databento_api_key",
}


def build_registry(settings: Settings) -> ProviderRegistry:
    secrets = {env: getattr(settings, attr).get_secret_value()
               for env, attr in _SECRET_FIELDS.items()}
    # Paid providers stay disabled: approval is a code/config change made with the owner.
    return ProviderRegistry(secrets=secrets, approved_paid=frozenset())
