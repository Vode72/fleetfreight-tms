"""loading and unloading references of an order and the flags that ask for them

2C-1b (D138).

- orders: pickup_reference and delivery_reference (at most 100 characters, NULL or not blank);
  they are not the booking number of a time slot (D120), and customer_reference stays the
  orderer's own reference for invoicing
- locations: requires_pickup_reference and requires_delivery_reference (like booking_required)
- customers: customer_reference_required (like po_required)
- audit_log: expression indexes on the order id in old_value and new_value, so the history of
  an order finds the change log rows of its lines, dangerous goods and temperature requirement

The downgrade drops the columns; the references written on orders are lost with them (the
change log keeps the values that were saved through the API).

Revision ID: b7e2c41d9a05
Revises: f0973a95e87f
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e2c41d9a05"
down_revision: str | None = "f0973a95e87f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FLAGS = (
    ("locations", "requires_pickup_reference"),
    ("locations", "requires_delivery_reference"),
    ("customers", "customer_reference_required"),
)
_REFERENCES = ("pickup_reference", "delivery_reference")


def upgrade() -> None:
    for column in _REFERENCES:
        op.add_column("orders", sa.Column(column, sa.String(length=100), nullable=True))
    op.create_check_constraint(
        "ck_orders_pickup_reference_not_blank",
        "orders",
        "pickup_reference IS NULL OR btrim(pickup_reference) <> ''",
    )
    op.create_check_constraint(
        "ck_orders_delivery_reference_not_blank",
        "orders",
        "delivery_reference IS NULL OR btrim(delivery_reference) <> ''",
    )
    for table, column in _FLAGS:
        op.add_column(
            table,
            sa.Column(column, sa.Boolean(), server_default=sa.text("false"), nullable=False),
        )
    op.create_index(
        "ix_audit_log_new_order_id", "audit_log", [sa.text("(new_value ->> 'order_id')")]
    )
    op.create_index(
        "ix_audit_log_old_order_id", "audit_log", [sa.text("(old_value ->> 'order_id')")]
    )


def downgrade() -> None:
    op.drop_index("ix_audit_log_old_order_id", table_name="audit_log")
    op.drop_index("ix_audit_log_new_order_id", table_name="audit_log")
    for table, column in reversed(_FLAGS):
        op.drop_column(table, column)
    for column in reversed(_REFERENCES):
        op.drop_constraint(f"ck_orders_{column}_not_blank", "orders", type_="check")
        op.drop_column("orders", column)
