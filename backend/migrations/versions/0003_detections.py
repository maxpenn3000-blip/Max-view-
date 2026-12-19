"""Detection audit table: every pattern the TA engine reported, with its status history.

Revision ID: 0003_detections
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_detections"
down_revision = "0002_candle_cache_and_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "detections",
        sa.Column("id", sa.String(200), primary_key=True),  # deterministic, from the engine
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("formed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("levels", JSONB, nullable=False),
        sa.Column("invalidation", sa.Text, nullable=False),
        sa.Column("invalidation_level", sa.Numeric(24, 10)),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("history", JSONB, nullable=False),
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("feed_class", sa.String(12), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint("direction IN ('bullish','bearish','neutral')",
                           name="ck_detection_direction"),
        sa.CheckConstraint("status IN ('unconfirmed','confirmed','mitigated','invalidated')",
                           name="ck_detection_status"),
    )
    op.create_index("ix_detections_lookup", "detections",
                    ["instrument_id", "timeframe", "detected_at"])


def downgrade() -> None:
    op.drop_table("detections")
