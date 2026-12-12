"""Foundation schema: instruments, provider symbols, candles, chart layouts, audit log.

Revision ID: 0001_foundation
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

TABLES = ["instruments", "provider_symbols", "candles", "chart_layouts", "audit_log"]


def upgrade() -> None:
    bind = op.get_bind()
    ac = "asset_class IN ('forex','stock','etf','future','commodity','index','crypto')"
    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("asset_class", sa.String(16), nullable=False, index=True),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("exchange", sa.String(32)),
        sa.Column("sector", sa.String(64)),
        sa.Column("proxies", JSONB, nullable=False, server_default="[]"),
        sa.Column("note", sa.Text),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint(ac, name="ck_asset_class"),
    )
    op.create_table(
        "provider_symbols",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_symbol", sa.String(64), nullable=False),
        sa.UniqueConstraint("instrument_id", "provider", name="uq_instrument_provider"),
        sa.UniqueConstraint("provider", "provider_symbol", name="uq_provider_symbol"),
    )
    op.create_table(
        "candles",
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("timeframe", sa.String(4), primary_key=True),
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("open", sa.Numeric(24, 10), nullable=False),
        sa.Column("high", sa.Numeric(24, 10), nullable=False),
        sa.Column("low", sa.Numeric(24, 10), nullable=False),
        sa.Column("close", sa.Numeric(24, 10), nullable=False),
        sa.Column("volume", sa.Numeric(30, 8)),
        sa.Column("feed_class", sa.String(12), nullable=False),
        sa.Column("delay_seconds", sa.Integer, nullable=False, server_default="0"),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint("feed_class IN ('realtime','delayed','historical','simulated')",
                           name="ck_candle_feed_class"),
        sa.CheckConstraint("timeframe IN ('1m','5m','15m','30m','1h','4h','1D','1W')",
                           name="ck_candle_timeframe"),
        sa.CheckConstraint("high >= low AND high >= open AND high >= close "
                           "AND low <= open AND low <= close", name="ck_candle_ohlc"),
        sa.CheckConstraint("volume IS NULL OR volume >= 0", name="ck_candle_volume"),
    )
    op.create_table(
        "chart_layouts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now(), index=True),
        sa.Column("actor", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("detail", JSONB, nullable=False, server_default="{}"),
    )
    # Use TimescaleDB when the server offers it (the Docker image does); plain
    # PostgreSQL works too, with the composite primary key as the time index.
    has_ts = bind.execute(sa.text(
        "SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb'")).scalar()
    if has_ts:
        op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        op.execute("SELECT create_hypertable('candles', 'ts', "
                   "chunk_time_interval => INTERVAL '7 days', if_not_exists => TRUE)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_candles_lookup "
               "ON candles (instrument_id, timeframe, ts DESC)")
    # Audit log is append-only: block UPDATE and DELETE at the database level.
    op.execute("""
        CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql;
    """)
    op.execute("CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
               "FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit_log_immutable()")
    for t in reversed(TABLES):
        op.drop_table(t)
