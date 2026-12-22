"""departments and the paying company

- departments (D141): a maintained list; the rows are not made here (demo data: the seed)
- users.department_id: the user's own department
- customers.default_department_id (D141) and customers.invoice_customer_id (D142: the company the
  customer's freight is invoiced to; not itself, not on the own company)
- orders.department_id and department_source (customer / user / manual). No CHECK requires a
  department of a confirmed order: orders confirmed before this revision have none and must stay
  updatable, so the confirmation rule is in `domain.order_validation`
- orders.payer_party_customer_id (D142): the party a paying company pays for
- orders.pickup_/delivery_instruction_visibility: the default is 'print' (D99); no row is changed
- audit_log.reason (D141): why, for a change that needs a reason. The append-only triggers stay

No existing order is changed. The downgrade drops the columns with their values, the reasons in
the change log included, and makes 'internal' the default visibility again.

Revision ID: c4d81f6e2b37
Revises: afd52caafc14
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4d81f6e2b37"
down_revision: str | None = "afd52caafc14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
# (table, column, referenced table)
_REFERENCES = (
    ("users", "department_id", "departments"),
    ("customers", "default_department_id", "departments"),
    ("customers", "invoice_customer_id", "customers"),
    ("orders", "department_id", "departments"),
    ("orders", "payer_party_customer_id", "customers"),
)
_VISIBILITIES = ("pickup_instruction_visibility", "delivery_instruction_visibility")


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", _UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_departments_name"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_departments_name_not_blank"),
    )
    for table, column, target in _REFERENCES:
        op.add_column(table, sa.Column(column, _UUID, nullable=True))
        op.create_foreign_key(
            f"fk_{table}_{column}", table, target, [column], ["id"], ondelete="RESTRICT"
        )
        op.create_index(f"ix_{table}_{column}", table, [column])
    op.create_check_constraint(
        "ck_customers_invoice_customer",
        "customers",
        "invoice_customer_id IS NULL OR (invoice_customer_id <> id AND type <> 'own_company')",
    )

    op.add_column("orders", sa.Column("department_source", sa.String(10), nullable=True))
    op.create_check_constraint(
        "ck_orders_department_source",
        "orders",
        "department_source IN ('customer', 'manual', 'user')",
    )
    op.create_check_constraint(
        "ck_orders_department_source_given",
        "orders",
        "(department_id IS NULL) = (department_source IS NULL)",
    )
    op.create_check_constraint(
        "ck_orders_payer_party",
        "orders",
        "payer_party_customer_id IS NULL OR (payer_customer_id IS NOT NULL"
        " AND payer_party_customer_id <> payer_customer_id)",
    )
    for column in _VISIBILITIES:
        op.alter_column("orders", column, server_default="print")

    op.add_column("audit_log", sa.Column("reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_audit_log_reason_not_blank", "audit_log", "reason IS NULL OR btrim(reason) <> ''"
    )


def downgrade() -> None:
    op.drop_constraint("ck_audit_log_reason_not_blank", "audit_log", type_="check")
    op.drop_column("audit_log", "reason")
    for column in _VISIBILITIES:
        op.alter_column("orders", column, server_default="internal")
    for name in (
        "ck_orders_payer_party",
        "ck_orders_department_source_given",
        "ck_orders_department_source",
    ):
        op.drop_constraint(name, "orders", type_="check")
    op.drop_column("orders", "department_source")
    op.drop_constraint("ck_customers_invoice_customer", "customers", type_="check")
    for table, column, _ in reversed(_REFERENCES):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
        op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
        op.drop_column(table, column)
    op.drop_table("departments")
