"""Candle fetch log (cache coverage) and price alerts.

Revision ID: 0002_candle_cache_and_alerts
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_candle_cache_and_alerts"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "candle_fetches",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint("range_end > range_start", name="ck_fetch_range"),
    )
    op.create_index("ix_candle_fetches_lookup", "candle_fetches",
                    ["instrument_id", "timeframe", "source", "range_start"])
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("price", sa.Numeric(24, 10), nullable=False),
        sa.Column("note", sa.String(200)),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("triggered_at", sa.DateTime(timezone=True)),
        sa.Column("trigger_price", sa.Numeric(24, 10)),
        sa.Column("trigger_source", sa.String(32)),
        sa.Column("trigger_feed_class", sa.String(12)),
        sa.CheckConstraint("direction IN ('above','below')", name="ck_alert_direction"),
        sa.CheckConstraint("status IN ('active','triggered','cancelled')", name="ck_alert_status"),
        sa.CheckConstraint("price > 0", name="ck_alert_price"),
        sa.CheckConstraint("trigger_feed_class IS NULL OR trigger_feed_class IN "
                           "('realtime','delayed')", name="ck_alert_trigger_feed"),
    )
    op.create_index("ix_alerts_active", "alerts", ["status", "instrument_id"])


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_table("candle_fetches")
