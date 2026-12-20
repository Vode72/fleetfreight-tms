"""minimum internal height of an order

D139: orders.min_internal_height_m, the load unit's internal height the goods need (metres,
NULL: no requirement). The form's Mega choice fills in 3.00; there is no mega flag (D75). The
check against a load unit is made when the order is planned onto a trip (2C-2 / phase 5).

The downgrade drops the column; the heights written on orders are lost with it (the change log
keeps the values that were saved through the API).

Revision ID: 669eaf58aa6d
Revises: b7e2c41d9a05
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "669eaf58aa6d"
down_revision: str | None = "b7e2c41d9a05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column(
            "min_internal_height_m",
            sa.Numeric(4, 2),
            nullable=True,
            comment="Internal height the load unit must have, metres (D139)",
        ),
    )
    op.create_check_constraint(
        "ck_orders_min_internal_height_m",
        "orders",
        "min_internal_height_m IS NULL OR min_internal_height_m > 0",
    )


def downgrade() -> None:
    op.drop_constraint("ck_orders_min_internal_height_m", "orders", type_="check")
    op.drop_column("orders", "min_internal_height_m")
