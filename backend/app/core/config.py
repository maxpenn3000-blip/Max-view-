"""Runtime configuration. All secrets come from the environment and stay server-side."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TV_", env_file=".env", extra="ignore")

    env: str = "development"
    database_url: str = "postgresql+asyncpg://traderview:devpass@localhost:5432/traderview"
    redis_url: str = "redis://localhost:6379/0"

    # Single-user auth. The password hash is produced by `python -m app.core.security hash`.
    secret_key: SecretStr = Field(default=SecretStr(""), description="HMAC key for sessions")
    owner_password_hash: SecretStr = SecretStr("")
    session_ttl_hours: int = 12
    cookie_secure: bool = False  # set true behind HTTPS
    login_attempts_per_minute: int = 10  # per client address
    login_attempts_global_per_minute: int = 120  # all clients together (bounds hashing CPU)
    # Extra browser origins allowed to make state-changing requests (comma-separated), for
    # unusual dev setups only. Same-origin requests never need this.
    allowed_origins: str = ""

    worker_heartbeat_seconds: float = 5.0
    worker_stale_after_seconds: float = 20.0
    worker_quotes: bool = True  # live quotes + alert evaluation in the worker
    worker_scanner: bool = True  # market snapshots for heatmap / screener
    scanner_interval_seconds: float = 300.0
    worker_news: bool = True  # poll news sources
    news_interval_seconds: float = 300.0
    # Official RSS feeds to poll (ids from app.news.rss.FEEDS); comma-separated in the env.
    news_feeds: str = "fed_press,eia_today"
    # Paper trading (simulated only; there is no live broker in this codebase).
    worker_paper: bool = True  # SL/TP/limit/stop triggers, daily-loss watch, equity snapshots
    paper_starting_balance: float = 100_000.0

    # Provider credentials (never sent to the browser; only "configured: yes/no" is exposed).
    oanda_api_token: SecretStr = SecretStr("")
    oanda_account_id: SecretStr = SecretStr("")
    oanda_environment: str = "practice"  # practice | live (live = data only; we never trade)
    alpaca_key_id: SecretStr = SecretStr("")
    alpaca_secret_key: SecretStr = SecretStr("")
    fred_api_key: SecretStr = SecretStr("")
    eia_api_key: SecretStr = SecretStr("")
    finnhub_api_key: SecretStr = SecretStr("")
    # Paid providers: adapters exist, disabled until the owner approves and adds a key.
    massive_api_key: SecretStr = SecretStr("")
    databento_api_key: SecretStr = SecretStr("")

    def extra_origins(self) -> frozenset[str]:
        return frozenset(o.strip().rstrip("/") for o in self.allowed_origins.split(",")
                         if o.strip())

    def require_secrets(self) -> None:
        missing = [
            n for n, v in (("TV_SECRET_KEY", self.secret_key),
                           ("TV_OWNER_PASSWORD_HASH", self.owner_password_hash))
            if not v.get_secret_value()
        ]
        if missing:
            raise RuntimeError(
                f"Missing required settings: {', '.join(missing)}. Run scripts/init-env.sh."
            )
        if len(self.secret_key.get_secret_value()) < 32:
            raise RuntimeError("TV_SECRET_KEY must be at least 32 characters")


@lru_cache
def get_settings() -> Settings:
    return Settings()
