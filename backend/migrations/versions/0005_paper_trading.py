"""Paper trading, risk engine and journal.

Revision ID: 0005_paper_trading
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0005_paper_trading"
down_revision = "0004_intel_and_news"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
PX = sa.Numeric(24, 10)
QTY = sa.Numeric(30, 10)


def _now() -> sa.Column:
    return sa.Column("created_at", TS, nullable=False, server_default=sa.func.now())


def _acct(index: bool = False) -> sa.Column:
    return sa.Column("account_id", sa.Integer,
                     sa.ForeignKey("paper_accounts.id", ondelete="CASCADE"), nullable=False,
                     index=index)


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("starting_balance", PX, nullable=False),
        sa.Column("cash", PX, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        _now(),
        sa.Column("archived_at", TS),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_paper_account_status"),
        sa.CheckConstraint("starting_balance > 0", name="ck_paper_account_balance"),
    )
    op.create_index("uq_one_active_paper_account", "paper_accounts", ["status"], unique=True,
                    postgresql_where=sa.text("status = 'active'"))

    op.create_table(
        "risk_settings",
        sa.Column("account_id", sa.Integer,
                  sa.ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("values", JSONB, nullable=False),
        sa.Column("pending", JSONB),
        sa.Column("pending_from", TS),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "paper_positions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _acct(),
        sa.Column("instrument_id", sa.Integer, sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("side", sa.String(5), nullable=False),
        sa.Column("qty", QTY, nullable=False),
        sa.Column("initial_qty", QTY, nullable=False),
        sa.Column("entry_price", PX, nullable=False),
        sa.Column("multiplier", sa.Numeric(20, 6), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("fx_entry", PX, nullable=False),
        sa.Column("initial_stop", PX),
        sa.Column("initial_risk", PX),
        sa.Column("realized_pnl", PX, nullable=False, server_default="0"),
        sa.Column("fees", PX, nullable=False, server_default="0"),
        sa.Column("exit_value", QTY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(6), nullable=False, server_default="open"),
        sa.Column("opened_at", TS, nullable=False),
        sa.Column("closed_at", TS),
        sa.Column("mark_price", PX, nullable=False),
        sa.Column("mark_at", TS, nullable=False),
        sa.Column("mark_source", sa.String(32), nullable=False),
        sa.Column("detection_id", sa.String(200)),
        sa.Column("note", sa.String(500)),
        sa.CheckConstraint("side IN ('long','short')", name="ck_position_side"),
        sa.CheckConstraint("status IN ('open','closed')", name="ck_position_status"),
        sa.CheckConstraint("qty >= 0 AND initial_qty > 0", name="ck_position_qty"),
    )
    op.create_index("ix_paper_positions_open", "paper_positions", ["account_id", "status"])

    op.create_table(
        "paper_orders",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _acct(),
        sa.Column("instrument_id", sa.Integer, sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("client_order_id", sa.String(64)),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("type", sa.String(10), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("qty", QTY, nullable=False),
        sa.Column("limit_price", PX),
        sa.Column("stop_price", PX),
        sa.Column("armed", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("sl_price", PX),
        sa.Column("tp_price", PX),
        sa.Column("position_id", UUID(as_uuid=True),
                  sa.ForeignKey("paper_positions.id", ondelete="CASCADE")),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("detection_id", sa.String(200)),
        sa.Column("note", sa.String(500)),
        _now(),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("filled_at", TS),
        sa.CheckConstraint("side IN ('buy','sell')", name="ck_order_side"),
        sa.CheckConstraint("type IN ('market','limit','stop','stop_limit')",
                           name="ck_order_type"),
        sa.CheckConstraint("role IN ('entry','stop_loss','take_profit','close')",
                           name="ck_order_role"),
        sa.CheckConstraint("status IN ('working','filled','cancelled','rejected')",
                           name="ck_order_status"),
        sa.CheckConstraint("qty > 0", name="ck_order_qty"),
        sa.UniqueConstraint("account_id", "client_order_id", name="uq_order_client_id"),
    )
    op.create_index("ix_paper_orders_working", "paper_orders", ["account_id", "status"])

    op.create_table(
        "paper_fills",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("order_id", UUID(as_uuid=True),
                  sa.ForeignKey("paper_orders.id", ondelete="CASCADE"), nullable=False),
        _acct(index=True),
        sa.Column("instrument_id", sa.Integer, sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("position_id", UUID(as_uuid=True),
                  sa.ForeignKey("paper_positions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", QTY, nullable=False),
        sa.Column("price", PX, nullable=False),
        sa.Column("fee", PX, nullable=False),
        sa.Column("fx_rate", PX, nullable=False),
        sa.Column("realized_pnl", PX),
        sa.Column("ts", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("basis", sa.String(10), nullable=False),
        sa.Column("slippage_bps", sa.Numeric(10, 4), nullable=False),
        sa.Column("quote_bid", PX),
        sa.Column("quote_ask", PX),
        sa.Column("quote_last", PX),
        sa.Column("quote_source", sa.String(32), nullable=False),
        sa.Column("quote_feed_class", sa.String(12), nullable=False),
        sa.Column("quote_as_of", TS, nullable=False),
        sa.CheckConstraint("basis IN ('quoted','modelled')", name="ck_fill_basis"),
        sa.CheckConstraint("quote_feed_class IN ('realtime','delayed')",
                           name="ck_fill_live_quote"),  # never simulated or historical
    )

    op.create_table(
        "risk_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        _acct(index=True),
        sa.Column("ts", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("accepted", sa.Boolean),
        sa.Column("symbol", sa.String(32)),
        sa.Column("order_id", UUID(as_uuid=True)),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("checks", JSONB, nullable=False, server_default="[]"),
        sa.Column("detail", JSONB, nullable=False, server_default="{}"),
    )
    # Append-only: the decision log cannot be edited or deleted. The trigger also blocks the
    # cascade from deleting a paper account, which is intended: a reset archives the account.
    op.execute("""
        CREATE FUNCTION risk_events_append_only() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'risk_events is append-only';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER risk_events_no_update_delete
        BEFORE UPDATE OR DELETE ON risk_events
        FOR EACH ROW EXECUTE FUNCTION risk_events_append_only();
    """)

    op.create_table(
        "lockouts",
        sa.Column("id", sa.Integer, primary_key=True),
        _acct(index=True),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        _now(),
        sa.Column("until", TS, nullable=False),
        sa.CheckConstraint("until > created_at", name="ck_lockout_until"),
    )

    op.create_table(
        "account_sessions",
        sa.Column("account_id", sa.Integer,
                  sa.ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("session_start", TS, primary_key=True),
        sa.Column("start_equity", PX, nullable=False),
        _now(),
    )

    op.create_table(
        "equity_snapshots",
        sa.Column("account_id", sa.Integer,
                  sa.ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ts", TS, primary_key=True),
        sa.Column("equity", PX, nullable=False),
        sa.Column("cash", PX, nullable=False),
        sa.Column("unrealized", PX, nullable=False),
        sa.Column("stale_marks", sa.SmallInteger, nullable=False, server_default="0"),
    )

    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        _acct(index=True),
        sa.Column("position_id", UUID(as_uuid=True),
                  sa.ForeignKey("paper_positions.id", ondelete="CASCADE"), unique=True),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("body", sa.Text, nullable=False, server_default=""),
        sa.Column("setup", sa.String(100)),
        sa.Column("tags", JSONB, nullable=False, server_default="[]"),
        sa.Column("rating", sa.SmallInteger),
        _now(),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="ck_journal_rating"),
    )

    op.create_table(
        "journal_images",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("entry_id", sa.Integer,
                  sa.ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("content_type", sa.String(20), nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("caption", sa.String(200)),
        _now(),
        sa.CheckConstraint("content_type IN ('image/png','image/jpeg','image/webp')",
                           name="ck_journal_image_type"),
    )


def downgrade() -> None:
    for t in ("journal_images", "journal_entries", "equity_snapshots", "account_sessions",
              "lockouts"):
        op.drop_table(t)
    op.execute("DROP TRIGGER IF EXISTS risk_events_no_update_delete ON risk_events")
    op.drop_table("risk_events")
    op.execute("DROP FUNCTION IF EXISTS risk_events_append_only()")
    for t in ("paper_fills", "paper_orders", "paper_positions", "risk_settings",
              "paper_accounts"):
        op.drop_table(t)
