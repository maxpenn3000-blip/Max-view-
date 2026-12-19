"""Relational schema. Tables arrive with the milestone that uses them."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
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
