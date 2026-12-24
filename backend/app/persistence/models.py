"""Relational schema. Tables arrive with the milestone that uses them."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ASSET_CLASSES = ("forex", "stock", "etf", "future", "commodity", "index", "crypto")
FEED_CLASSES = ("realtime", "delayed", "historical", "simulated")
TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    pass


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (CheckConstraint(_in("asset_class", ASSET_CLASSES), name="ck_asset_class"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    asset_class: Mapped[str] = mapped_column(String(16), index=True)
    currency: Mapped[str] = mapped_column(String(8))
    exchange: Mapped[str | None] = mapped_column(String(32))
    sector: Mapped[str | None] = mapped_column(String(64))
    proxies: Mapped[list[str]] = mapped_column(JSONB, default=list)
    note: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    provider_symbols: Mapped[list[ProviderSymbol]] = relationship(
        back_populates="instrument", cascade="all, delete-orphan", lazy="selectin"
    )


class ProviderSymbol(Base):
    __tablename__ = "provider_symbols"
    __table_args__ = (
        UniqueConstraint("instrument_id", "provider", name="uq_instrument_provider"),
        UniqueConstraint("provider", "provider_symbol", name="uq_provider_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(32))
    provider_symbol: Mapped[str] = mapped_column(String(64))

    instrument: Mapped[Instrument] = relationship(back_populates="provider_symbols")


class CandleRow(Base):
    """OHLCV bars with mandatory provenance. A TimescaleDB hypertable when available."""

    __tablename__ = "candles"
    __table_args__ = (
        CheckConstraint(_in("feed_class", FEED_CLASSES), name="ck_candle_feed_class"),
        CheckConstraint(_in("timeframe", TIMEFRAMES), name="ck_candle_timeframe"),
        CheckConstraint("high >= low AND high >= open AND high >= close "
                        "AND low <= open AND low <= close", name="ck_candle_ohlc"),
        CheckConstraint("volume IS NULL OR volume >= 0", name="ck_candle_volume"),
    )

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(4), primary_key=True)
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    high: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    low: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    close: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    volume: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    feed_class: Mapped[str] = mapped_column(String(12))
    delay_seconds: Mapped[int] = mapped_column(default=0)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                  server_default=func.now())


class ChartLayout(Base):
    """Saved chart configuration: panes, symbols, timeframes, indicators, drawings."""

    __tablename__ = "chart_layouts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now(), onupdate=func.now())


class AuditLog(Base):
    """Append-only record of security- and trading-relevant actions."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                         index=True)
    actor: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class CandleFetch(Base):
    """A window of closed bars already fetched from a source (the cache's coverage map)."""

    __tablename__ = "candle_fetches"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(4))
    source: Mapped[str] = mapped_column(String(32))
    range_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    range_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())


class Alert(Base):
    """Price alert. Triggers only on real (realtime or delayed) quotes, never simulated."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    direction: Mapped[str] = mapped_column(String(8))  # above | below
    price: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    note: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trigger_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    trigger_source: Mapped[str | None] = mapped_column(String(32))
    trigger_feed_class: Mapped[str | None] = mapped_column(String(12))

    instrument: Mapped[Instrument] = relationship(lazy="joined")


class DetectionRow(Base):
    """Audit record of a TA detection. Upserted on every analysis run; ``first_seen_at`` is
    when the platform first reported it, ``status_changed_at`` when its status last moved."""

    __tablename__ = "detections"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(4))
    kind: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(8))
    formed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12))
    levels: Mapped[dict[str, Any]] = mapped_column(JSONB)
    invalidation: Mapped[str] = mapped_column(Text)
    invalidation_level: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    explanation: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    engine_version: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(32))
    feed_class: Mapped[str] = mapped_column(String(12))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                    server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                   server_default=func.now())
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                        server_default=func.now())


class ConfirmationRun(Base):
    """Audit of every cross-market confirmation evaluation, with its full evidence."""

    __tablename__ = "confirmation_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    detection_id: Mapped[str | None] = mapped_column(String(200))
    timeframe: Mapped[str] = mapped_column(String(4))
    direction: Mapped[str] = mapped_column(String(8))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(24))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    engine_version: Mapped[str] = mapped_column(String(32))
    graph_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())


class NewsItem(Base):
    """A headline from a news source: linked, not republished in full."""

    __tablename__ = "news_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(200))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    headline: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(200))
    publisher: Mapped[str | None] = mapped_column(String(100))
    symbols: Mapped[list[str]] = mapped_column(JSONB, default=list)
    categories: Mapped[list[str]] = mapped_column(JSONB, default=list)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())


# ---------------------------------------------------------------- paper trading (M6)
ORDER_SIDES = ("buy", "sell")
ORDER_TYPES = ("market", "limit", "stop", "stop_limit")
ORDER_ROLES = ("entry", "stop_loss", "take_profit", "close")
ORDER_STATUSES = ("working", "filled", "cancelled", "rejected")


class PaperAccount(Base):
    """A simulated account. Exactly one is active; a reset archives it and opens a new one."""

    __tablename__ = "paper_accounts"
    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_paper_account_status"),
        Index("uq_one_active_paper_account", "status", unique=True,
              postgresql_where="status = 'active'"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    starting_balance: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    cash: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RiskSettingsRow(Base):
    __tablename__ = "risk_settings"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSONB)
    pending: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # looser changes, scheduled
    pending_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now(), onupdate=func.now())


class PaperPosition(Base):
    __tablename__ = "paper_positions"
    __table_args__ = (
        CheckConstraint("side IN ('long','short')", name="ck_position_side"),
        CheckConstraint("status IN ('open','closed')", name="ck_position_status"),
        CheckConstraint("qty >= 0 AND initial_qty > 0", name="ck_position_qty"),
        Index("ix_paper_positions_open", "account_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          default=uuid.uuid4)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    side: Mapped[str] = mapped_column(String(5))
    qty: Mapped[Decimal] = mapped_column(Numeric(30, 10))
    initial_qty: Mapped[Decimal] = mapped_column(Numeric(30, 10))
    entry_price: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    multiplier: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    currency: Mapped[str] = mapped_column(String(8))
    fx_entry: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    initial_stop: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    initial_risk: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))  # USD
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(24, 10), default=0)  # gross, USD
    fees: Mapped[Decimal] = mapped_column(Numeric(24, 10), default=0)
    exit_value: Mapped[Decimal] = mapped_column(Numeric(30, 10), default=0)  # sum(px*qty) closed
    status: Mapped[str] = mapped_column(String(6), default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mark_price: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    mark_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mark_source: Mapped[str] = mapped_column(String(32))
    detection_id: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(500))

    instrument: Mapped[Instrument] = relationship(lazy="joined")


class PaperOrder(Base):
    __tablename__ = "paper_orders"
    __table_args__ = (
        CheckConstraint(_in("side", ORDER_SIDES), name="ck_order_side"),
        CheckConstraint(_in("type", ORDER_TYPES), name="ck_order_type"),
        CheckConstraint(_in("role", ORDER_ROLES), name="ck_order_role"),
        CheckConstraint(_in("status", ORDER_STATUSES), name="ck_order_status"),
        CheckConstraint("qty > 0", name="ck_order_qty"),
        UniqueConstraint("account_id", "client_order_id", name="uq_order_client_id"),
        Index("ix_paper_orders_working", "account_id", "status"),
        CheckConstraint("trail_kind IS NULL OR trail_kind IN ('amount', 'percent')",
                        name="ck_order_trail_kind"),
        CheckConstraint("(trail_kind IS NULL) = (trail_value IS NULL)", name="ck_order_trail"),
        CheckConstraint("trail_value IS NULL OR (trail_value > 0 AND "
                        "(trail_kind = 'amount' OR trail_value < 100))",
                        name="ck_order_trail_value"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          default=uuid.uuid4)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    client_order_id: Mapped[str | None] = mapped_column(String(64))
    side: Mapped[str] = mapped_column(String(4))
    type: Mapped[str] = mapped_column(String(10))
    role: Mapped[str] = mapped_column(String(12))
    qty: Mapped[Decimal] = mapped_column(Numeric(30, 10))
    limit_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    stop_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    armed: Mapped[bool] = mapped_column(Boolean, default=False)
    sl_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))  # bracket, entries only
    tp_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    # Trailing stop. On a stop_loss order: it trails, ``trail_ref`` is the best exit price
    # seen (highest bid / lowest ask) and ``stop_price`` the current stop. On an entry order:
    # the stop-loss it will get when filled trails (``trail_ref`` unused).
    trail_kind: Mapped[str | None] = mapped_column(String(8))  # amount | percent
    trail_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    trail_ref: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    position_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("paper_positions.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(Text)  # rejection / cancellation reason
    detection_id: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(500))
    # Set explicitly by the engine/broker (no SQL onupdate: values must stay readable after
    # the session closes).
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=lambda: datetime.now(UTC))
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    instrument: Mapped[Instrument] = relationship(lazy="joined")


class PaperFill(Base):
    """One execution, with the exact quote it was priced from."""

    __tablename__ = "paper_fills"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("paper_orders.id", ondelete="CASCADE"))
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"),
                                            index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    position_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("paper_positions.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[Decimal] = mapped_column(Numeric(30, 10))
    price: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    fee: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    fx_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))  # closing fills
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    basis: Mapped[str] = mapped_column(String(10))  # quoted | modelled
    slippage_bps: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    quote_bid: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    quote_ask: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    quote_last: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    quote_source: Mapped[str] = mapped_column(String(32))
    quote_feed_class: Mapped[str] = mapped_column(String(12))
    quote_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    instrument: Mapped[Instrument] = relationship(lazy="joined")


class RiskEvent(Base):
    """Append-only record of every risk decision (a database trigger forbids edits)."""

    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"),
                                            index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(40))
    accepted: Mapped[bool | None] = mapped_column(Boolean)
    symbol: Mapped[str | None] = mapped_column(String(32))
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    message: Mapped[str] = mapped_column(Text)
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class Lockout(Base):
    __tablename__ = "lockouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"),
                                            index=True)
    reason: Mapped[str] = mapped_column(String(20))  # daily_loss | self
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AccountSession(Base):
    """Equity at the start of a risk session: the baseline for the daily-loss limit."""

    __tablename__ = "account_sessions"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True)
    session_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    start_equity: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    equity: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    cash: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    unrealized: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    stale_marks: Mapped[int] = mapped_column(SmallInteger, default=0)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"),
                                            index=True)
    position_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("paper_positions.id", ondelete="CASCADE"), unique=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    setup: Mapped[str | None] = mapped_column(String(100))
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now(), onupdate=func.now())


class JournalImage(Base):
    __tablename__ = "journal_images"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          default=uuid.uuid4)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"),
                                          index=True)
    content_type: Mapped[str] = mapped_column(String(20))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    size: Mapped[int] = mapped_column()
    sha256: Mapped[str] = mapped_column(String(64))
    caption: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
