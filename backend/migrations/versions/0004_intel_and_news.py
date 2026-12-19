"""Confirmation-run audit table and news items.

Revision ID: 0004_intel_and_news
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_intel_and_news"
down_revision = "0003_detections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "confirmation_runs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_id", sa.Integer,
                  sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("detection_id", sa.String(200)),  # the detection it was asked about, if any
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("result", JSONB, nullable=False),  # full evidence, stats and limitations
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("graph_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint("state IN ('agree','disagree','mixed','missing_data',"
                           "'insufficient_evidence')", name="ck_confirmation_state"),
    )
    op.create_index("ix_confirmation_runs_detection", "confirmation_runs",
                    ["detection_id", "created_at"])
    op.create_table(
        "news_items",
        sa.Column("id", sa.String(64), primary_key=True),  # sha256(source + external id)
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("headline", sa.Text, nullable=False),
        sa.Column("summary", sa.Text),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("author", sa.String(200)),
        sa.Column("publisher", sa.String(100)),
        sa.Column("symbols", JSONB, nullable=False, server_default="[]"),
        sa.Column("categories", JSONB, nullable=False, server_default="[]"),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_index("ix_news_published", "news_items", [sa.text("published_at DESC")])
    op.create_index("ix_news_symbols", "news_items", ["symbols"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_table("news_items")
    op.drop_table("confirmation_runs")
