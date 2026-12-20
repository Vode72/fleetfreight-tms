"""incoterms as the payer basis

D140: the delivery term (Incoterms) is what the order stores; the freight terms (prepaid /
collect) are derived from it and no longer stored.

- orders.incoterms is renamed incoterm_code (its values are kept) and checked against the
  Incoterms 2020 rules; incoterm_place (e.g. "Hamburg", at most 100 characters, only with a
  code, not blank) and incoterm_version (default '2020', the only version for now) are added
- orders.freight_terms is dropped: the suggestion reads the Incoterm alone
- orders.payer_source becomes 'incoterm' / 'order_rule' / 'manual':
  - incoterm: the payer follows the Incoterm (a goods order of an external orderer whose
    Incoterm names a side: EXW, FCA -> consignee; CPT, CIP, DAP, DPU, DDP -> shipper)
  - order_rule: the payer follows the order itself (an internal order -> the own company, any
    other order type -> the orderer, a goods order without a usable Incoterm -> the orderer)
  - manual: set by hand, kept as it is
  A derived payer becomes 'incoterm' or 'order_rule' where that rule gives the stored payer
  now, else 'manual': the old rules put the freight terms before the Incoterm (DAP + collect
  derived the consignee), and such a payer must not change unnoticed at the next save. The
  stored payer itself is not changed here. The upgrade stops if a 'derived' row is left.

The downgrade turns 'incoterm' and 'order_rule' back into 'derived', renames the code back and
drops the place and the version; the dropped freight terms come back empty (they cannot be
restored, and the confirmation snapshots keep the values they had).

Revision ID: afd52caafc14
Revises: 669eaf58aa6d
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "afd52caafc14"
down_revision: str | None = "669eaf58aa6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_orders_incoterms", "orders", type_="check")
    op.alter_column("orders", "incoterms", new_column_name="incoterm_code")
    op.create_check_constraint(
        "ck_orders_incoterm_code",
        "orders",
        "incoterm_code IN ('CFR', 'CIF', 'CIP', 'CPT', 'DAP', 'DDP', 'DPU', 'EXW', 'FAS', 'FCA',"
        " 'FOB')",
    )
    op.add_column("orders", sa.Column("incoterm_place", sa.String(100), nullable=True))
    op.add_column(
        "orders",
        sa.Column("incoterm_version", sa.String(4), server_default="2020", nullable=False),
    )
    op.create_check_constraint(
        "ck_orders_incoterm_version", "orders", "incoterm_version IN ('2020')"
    )
    op.create_check_constraint(
        "ck_orders_incoterm_place",
        "orders",
        "incoterm_place IS NULL OR (incoterm_code IS NOT NULL AND btrim(incoterm_place) <> '')",
    )

    op.drop_constraint("ck_orders_payer_source", "orders", type_="check")
    op.alter_column("orders", "payer_source", server_default=None)
    # A derived payer is marked by the rule that gives the same payer now. Where the old rules
    # gave another one (freight terms came before the Incoterm, e.g. DAP + collect), the payer is
    # marked manual, so the next save does not change it unnoticed. Rule 1 tells an internal
    # order by the orderer's type 'own_company', as `domain.payer` does (db/orders.py).
    op.execute(
        """
        UPDATE orders AS o SET payer_source = CASE
            WHEN o.order_type = 'goods' AND c.type <> 'own_company'
                 AND o.incoterm_code IN ('CPT', 'CIP', 'DAP', 'DPU', 'DDP')
            THEN CASE
                WHEN o.payer_customer_id IS NULL
                     OR o.payer_customer_id = o.shipper_customer_id THEN 'incoterm'
                ELSE 'manual' END
            WHEN o.order_type = 'goods' AND c.type <> 'own_company'
                 AND o.incoterm_code IN ('EXW', 'FCA')
            THEN CASE
                WHEN o.payer_customer_id IS NULL
                     OR o.payer_customer_id = o.consignee_customer_id THEN 'incoterm'
                ELSE 'manual' END
            WHEN o.payer_customer_id IS NULL OR o.payer_customer_id = o.customer_id
            THEN 'order_rule'
            ELSE 'manual'
        END
        FROM customers AS c
        WHERE c.id = o.customer_id AND o.payer_source = 'derived'
        """
    )
    left = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM orders WHERE payer_source = 'derived'"))
        .scalar_one()
    )
    if left:
        raise RuntimeError(
            f"{left} order(s) still have payer_source 'derived' (no orderer row to read its"
            " type from?): mark them 'incoterm', 'order_rule' or 'manual' before this upgrade"
        )
    op.alter_column("orders", "payer_source", server_default="order_rule")
    op.create_check_constraint(
        "ck_orders_payer_source",
        "orders",
        "payer_source IN ('incoterm', 'manual', 'order_rule')",
    )

    op.drop_constraint("ck_orders_freight_terms", "orders", type_="check")
    op.drop_column("orders", "freight_terms")


def downgrade() -> None:
    op.add_column("orders", sa.Column("freight_terms", sa.String(10), nullable=True))
    op.create_check_constraint(
        "ck_orders_freight_terms", "orders", "freight_terms IN ('collect', 'prepaid')"
    )

    op.drop_constraint("ck_orders_payer_source", "orders", type_="check")
    op.execute(
        "UPDATE orders SET payer_source = 'derived'"
        " WHERE payer_source IN ('incoterm', 'order_rule')"
    )
    op.alter_column("orders", "payer_source", server_default="derived")
    op.create_check_constraint(
        "ck_orders_payer_source", "orders", "payer_source IN ('derived', 'manual')"
    )

    op.drop_constraint("ck_orders_incoterm_place", "orders", type_="check")
    op.drop_constraint("ck_orders_incoterm_version", "orders", type_="check")
    op.drop_column("orders", "incoterm_version")
    op.drop_column("orders", "incoterm_place")
    op.drop_constraint("ck_orders_incoterm_code", "orders", type_="check")
    op.alter_column("orders", "incoterm_code", new_column_name="incoterms")
    op.create_check_constraint(
        "ck_orders_incoterms",
        "orders",
        "incoterms IN ('CFR', 'CIF', 'CIP', 'CPT', 'DAP', 'DDP', 'DPU', 'EXW', 'FAS', 'FCA',"
        " 'FOB')",
    )
