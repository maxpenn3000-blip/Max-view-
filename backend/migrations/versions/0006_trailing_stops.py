"""Trailing stop-losses on paper orders.

Revision ID: 0006_trailing_stops
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_trailing_stops"
down_revision = "0005_paper_trading"
branch_labels = None
depends_on = None

PX = sa.Numeric(24, 10)


def upgrade() -> None:
    op.add_column("paper_orders", sa.Column("trail_kind", sa.String(8)))
    op.add_column("paper_orders", sa.Column("trail_value", PX))
    op.add_column("paper_orders", sa.Column("trail_ref", PX))
    op.create_check_constraint(
        "ck_order_trail_kind", "paper_orders",
        "trail_kind IS NULL OR trail_kind IN ('amount', 'percent')")
    op.create_check_constraint(
        "ck_order_trail", "paper_orders", "(trail_kind IS NULL) = (trail_value IS NULL)")
    op.create_check_constraint(
        "ck_order_trail_value", "paper_orders",
        "trail_value IS NULL OR (trail_value > 0 AND (trail_kind = 'amount' OR trail_value < 100))")


def downgrade() -> None:
    for name in ("ck_order_trail_value", "ck_order_trail", "ck_order_trail_kind"):
        op.drop_constraint(name, "paper_orders", type_="check")
    for col in ("trail_ref", "trail_value", "trail_kind"):
        op.drop_column("paper_orders", col)
