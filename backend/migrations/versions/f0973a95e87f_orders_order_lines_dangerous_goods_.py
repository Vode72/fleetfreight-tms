"""orders, order lines, dangerous goods, temperature requirements, holds and the audit log

2C-1a (D22, D36, D37, D40, D44, D54, D80, D116, D117, D121-D125, D129-D132). No API yet.

- orders with order_lines, dangerous_goods and temperature_requirements (one per order);
  order_code_counters for the gap-free order code series (no counter row here: the service
  creates the series on first use)
- audit_log (D129): append-only, a trigger refuses UPDATE, DELETE and TRUNCATE
- holds (D117, D125): targets customer, carrier and order; a trigger refuses DELETE and any
  change other than releasing a hold (the released_* columns) and its comment; an order's own
  hold cannot be set on a draft or a quote (D133); trip, job and invoice targets are added by
  later revisions together with a wider CHECK
- customers: default_delivery_time_type, po_required, is_occasional
- orders: a trigger lets only a draft or a quote order be deleted (D131, D132; rule 9), keeps
  the order code and the confirmation (time, person, snapshot) unchangeable once set, and
  refuses TRUNCATE (also through a CASCADE from another table)
- order_code_counters: the number only grows (the series has no gaps and no repeats)

The TRUNCATE guards are statement triggers; a deliberate cleanup (tests) runs in a transaction
with `SET LOCAL session_replication_role = replica` (superuser only), which skips them.

The CHECK lists are written out here (a migration is frozen); the domain modules hold the same
values and tests keep them in step. The CHECK constraints, columns and indexes were generated
from the models, the triggers are written by hand.

Downgrade drops everything above in reverse order, but refuses (RAISE EXCEPTION) while the data
would be lost: any order beyond a draft or a quote, any audit_log row or any hold. An empty
schema or one with drafts and quotes only downgrades.

Revision ID: f0973a95e87f
Revises: 2208fb77958d
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f0973a95e87f"
down_revision: str | None = "2208fb77958d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_UNCODED_STATES = "('draft', 'quote', 'quoted', 'received', 'rejected')"

# (name, table, event, row or statement, function body)
_TRIGGERS = (
    (
        "audit_log_append_only",
        "audit_log",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        """,
    ),
    (
        "audit_log_no_truncate",
        "audit_log",
        "BEFORE TRUNCATE",
        "STATEMENT",
        """
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only: TRUNCATE is not allowed'
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        """,
    ),
    (
        "orders_delete_guard",
        "orders",
        "BEFORE DELETE",
        "ROW",
        """
        BEGIN
            IF OLD.status NOT IN ('draft', 'quote') THEN
                RAISE EXCEPTION 'order % in state % is not deleted: only a draft or a quote is',
                    OLD.id, OLD.status USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN OLD;
        END;
        """,
    ),
    (
        "orders_no_truncate",
        "orders",
        "BEFORE TRUNCATE",
        "STATEMENT",
        """
        BEGIN
            RAISE EXCEPTION 'orders is not truncated: realised orders are never removed'
                USING ERRCODE = 'restrict_violation';
        END;
        """,
    ),
    (
        "orders_immutable",
        "orders",
        "BEFORE UPDATE",
        "ROW",
        f"""
        BEGIN
            IF OLD.order_code IS NOT NULL AND NEW.order_code IS DISTINCT FROM OLD.order_code THEN
                RAISE EXCEPTION 'order % keeps its code %', OLD.id, OLD.order_code
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.status NOT IN {_UNCODED_STATES} AND NEW.status IN {_UNCODED_STATES} THEN
                RAISE EXCEPTION 'order % cannot go from % back to %, a state without a code',
                    OLD.id, OLD.status, NEW.status
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
                OR (OLD.confirmed_by IS NOT NULL
                    AND NEW.confirmed_by IS DISTINCT FROM OLD.confirmed_by)
                OR (OLD.confirmed_snapshot IS NOT NULL
                    AND NEW.confirmed_snapshot IS DISTINCT FROM OLD.confirmed_snapshot)
            THEN
                RAISE EXCEPTION 'the confirmation of order % does not change', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "order_code_counters_grow_only",
        "order_code_counters",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'the order code series % is not deleted', OLD.series
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.next_number < OLD.next_number THEN
                RAISE EXCEPTION 'the order code series % only grows: % -> %',
                    OLD.series, OLD.next_number, NEW.next_number
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "holds_immutable",
        "holds",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        DECLARE
            released_columns text[] := ARRAY['released_by', 'released_at', 'release_reason', 'comment'];
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'a hold is released, not deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.released_at IS NOT NULL THEN
                RAISE EXCEPTION 'a released hold cannot be changed'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (to_jsonb(NEW) - released_columns) IS DISTINCT FROM (to_jsonb(OLD) - released_columns)
            THEN
                RAISE EXCEPTION 'only the release and the comment of a hold can change'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "holds_order_state_guard",
        "holds",
        "BEFORE INSERT",
        "ROW",
        """
        DECLARE
            order_status text;
        BEGIN
            IF NEW.order_id IS NOT NULL THEN
                SELECT status INTO order_status FROM orders WHERE id = NEW.order_id;
                IF order_status IN ('draft', 'quote') THEN
                    RAISE EXCEPTION 'a hold cannot be set on order % in state %',
                        NEW.order_id, order_status
                        USING ERRCODE = 'integrity_constraint_violation';
                END IF;
            END IF;
            RETURN NEW;
        END;
        """,
    ),
)


def _create_triggers() -> None:
    for name, table, event, scope, body in _TRIGGERS:
        op.execute(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $fn$ {body} $fn$")
        op.execute(
            f"CREATE TRIGGER trg_{name} {event} ON {table} FOR EACH {scope} EXECUTE FUNCTION {name}()"
        )


def _drop_triggers() -> None:
    for name, table, _event, _scope, _body in reversed(_TRIGGERS):
        op.execute(f"DROP TRIGGER trg_{name} ON {table}")
        op.execute(f"DROP FUNCTION {name}()")


def _refuse_downgrade_with_data() -> None:
    """The downgrade would delete realised orders, the change log and holds: refuse."""
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM orders WHERE status NOT IN ('draft', 'quote')) THEN
                RAISE EXCEPTION 'downgrade refused: orders beyond a draft or a quote exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM audit_log) THEN
                RAISE EXCEPTION 'downgrade refused: audit_log has rows'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM holds) THEN
                RAISE EXCEPTION 'downgrade refused: holds exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
        END;
        $guard$
        """
    )


def upgrade() -> None:
    op.create_table(
        "order_code_counters",
        sa.Column("series", sa.String(length=10), nullable=False),
        sa.Column("next_number", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("series ~ '^[A-Z]{2,10}$'", name="ck_order_code_counters_series"),
        sa.CheckConstraint("next_number >= 1", name="ck_order_code_counters_next_number"),
        sa.PrimaryKeyConstraint("series"),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("field", sa.String(length=100), nullable=True),
        sa.Column("old_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("changed_by", sa.UUID(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("request_id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "(action = 'update' AND field IS NOT NULL AND old_value IS NOT NULL AND new_value IS NOT NULL) OR (action = 'create' AND field IS NULL AND old_value IS NULL AND new_value IS NOT NULL) OR (action = 'delete' AND field IS NULL AND old_value IS NOT NULL AND new_value IS NULL)",
            name="ck_audit_log_shape",
        ),
        sa.CheckConstraint("action IN ('create', 'delete', 'update')", name="ck_audit_log_action"),
        sa.CheckConstraint(
            "entity_type IN ('carrier', 'customer', 'dangerous_goods', 'hold', 'job', 'leg', 'node', 'node_appointment', 'order', 'order_line', 'temperature_requirements', 'trip')",
            name="ck_audit_log_entity_type",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"], ["users.id"], name="fk_audit_log_changed_by", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_audit_log_entity", "audit_log", ["entity_type", "entity_id", "changed_at"], unique=False
    )
    op.create_index("ix_audit_log_request_id", "audit_log", ["request_id"], unique=False)
    op.create_table(
        "orders",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_code", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("order_type", sa.String(length=20), server_default="goods", nullable=False),
        sa.Column("load_type", sa.String(length=3), nullable=True),
        sa.Column("source", sa.String(length=10), server_default="manual", nullable=False),
        sa.Column("quote_valid_until", sa.Date(), nullable=True),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("contact_id", sa.UUID(), nullable=True),
        sa.Column("payer_customer_id", sa.UUID(), nullable=True),
        sa.Column("payer_source", sa.String(length=10), server_default="derived", nullable=False),
        sa.Column("shipper_customer_id", sa.UUID(), nullable=True),
        sa.Column("consignee_customer_id", sa.UUID(), nullable=True),
        sa.Column("pickup_location_id", sa.UUID(), nullable=True),
        sa.Column("delivery_location_id", sa.UUID(), nullable=True),
        sa.Column("pickup_earliest_date", sa.Date(), nullable=True),
        sa.Column("pickup_earliest_time", sa.Time(), nullable=True),
        sa.Column("pickup_latest_date", sa.Date(), nullable=True),
        sa.Column("pickup_latest_time", sa.Time(), nullable=True),
        sa.Column("delivery_earliest_date", sa.Date(), nullable=True),
        sa.Column("delivery_earliest_time", sa.Time(), nullable=True),
        sa.Column("delivery_latest_date", sa.Date(), nullable=True),
        sa.Column("delivery_latest_time", sa.Time(), nullable=True),
        sa.Column("delivery_time_type", sa.String(length=20), nullable=True),
        sa.Column("customer_reference", sa.String(length=100), nullable=True),
        sa.Column("po_number", sa.String(length=100), nullable=True),
        sa.Column("freight_terms", sa.String(length=10), nullable=True),
        sa.Column("incoterms", sa.String(length=3), nullable=True),
        sa.Column("goods_category", sa.String(length=20), nullable=True),
        sa.Column("high_value_category", sa.String(length=20), nullable=True),
        sa.Column("tail_lift", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("xl_certified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("coil_well", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("tir_cable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("top_loading", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "customs_required", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("declared_value_cents", sa.BigInteger(), nullable=True),
        sa.Column("declared_value_currency", sa.String(length=3), nullable=True),
        sa.Column("note_internal", sa.Text(), nullable=True),
        sa.Column("note_carrier", sa.Text(), nullable=True),
        sa.Column("note_freight_exchange", sa.Text(), nullable=True),
        sa.Column("pickup_instruction", sa.Text(), nullable=True),
        sa.Column(
            "pickup_instruction_visibility",
            sa.String(length=10),
            server_default="internal",
            nullable=False,
        ),
        sa.Column("delivery_instruction", sa.Text(), nullable=True),
        sa.Column(
            "delivery_instruction_visibility",
            sa.String(length=10),
            server_default="internal",
            nullable=False,
        ),
        sa.Column("caused_by_order_id", sa.UUID(), nullable=True),
        sa.Column("copied_from_order_id", sa.UUID(), nullable=True),
        sa.Column("split_from_order_id", sa.UUID(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.UUID(), nullable=True),
        sa.Column("confirmed_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(confirmed_at IS NOT NULL) = (status IN ('cancelled', 'delivered', 'in_transit', 'invoiced', 'open', 'planned', 'routed'))",
            name="ck_orders_confirmed_at_state",
        ),
        sa.CheckConstraint(
            "(delivery_earliest_date, coalesce(delivery_earliest_time, TIME '00:00')) <= (delivery_latest_date, coalesce(delivery_latest_time, TIME '23:59:59.999999'))",
            name="ck_orders_delivery_window_order",
        ),
        sa.CheckConstraint(
            "(order_code IS NULL) = (status IN ('draft', 'quote', 'quoted', 'received', 'rejected'))",
            name="ck_orders_order_code_state",
        ),
        sa.CheckConstraint(
            "(pickup_earliest_date, coalesce(pickup_earliest_time, TIME '00:00')) <= (pickup_latest_date, coalesce(pickup_latest_time, TIME '23:59:59.999999'))",
            name="ck_orders_pickup_window_order",
        ),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancel_reason IS NOT NULL) AND (cancel_reason IS NULL OR btrim(cancel_reason) <> '')",
            name="ck_orders_cancel_reason",
        ),
        sa.CheckConstraint(
            "(status = 'rejected') = (reject_reason IS NOT NULL) AND (reject_reason IS NULL OR btrim(reject_reason) <> '')",
            name="ck_orders_reject_reason",
        ),
        sa.CheckConstraint(
            "customer_reference IS NULL OR btrim(customer_reference) <> ''",
            name="ck_orders_customer_reference_not_blank",
        ),
        sa.CheckConstraint(
            "declared_value_currency IS NULL OR declared_value_currency ~ '^[A-Z]{3}$'",
            name="ck_orders_declared_value_currency",
        ),
        sa.CheckConstraint(
            "delivery_instruction_visibility IN ('internal', 'print')",
            name="ck_orders_delivery_instruction_visibility",
        ),
        sa.CheckConstraint(
            "delivery_time_type IN ('ETA', 'FIX', 'TERMIN', 'TO_BE_AGREED')",
            name="ck_orders_delivery_time_type",
        ),
        sa.CheckConstraint(
            "delivery_time_type IS DISTINCT FROM 'FIX' OR delivery_earliest_date IS NULL OR delivery_latest_date IS NULL OR (delivery_earliest_date = delivery_latest_date AND (delivery_earliest_time IS NULL) = (delivery_latest_time IS NULL))",
            name="ck_orders_delivery_fix",
        ),
        sa.CheckConstraint(
            "delivery_time_type IS DISTINCT FROM 'TERMIN' OR delivery_latest_date IS NULL OR delivery_latest_time IS NOT NULL",
            name="ck_orders_delivery_termin",
        ),
        sa.CheckConstraint(
            "freight_terms IN ('collect', 'prepaid')", name="ck_orders_freight_terms"
        ),
        sa.CheckConstraint(
            "goods_category IN ('chemical', 'feed', 'food', 'general', 'medicine')",
            name="ck_orders_goods_category",
        ),
        sa.CheckConstraint(
            "high_value_category IN ('alcohol', 'electronics', 'pharmaceuticals', 'tobacco', 'valuables')",
            name="ck_orders_high_value_category",
        ),
        sa.CheckConstraint(
            "incoterms IN ('CFR', 'CIF', 'CIP', 'CPT', 'DAP', 'DDP', 'DPU', 'EXW', 'FAS', 'FCA', 'FOB')",
            name="ck_orders_incoterms",
        ),
        sa.CheckConstraint("load_type IN ('FTL', 'LTL', 'PTL')", name="ck_orders_load_type"),
        sa.CheckConstraint(
            "load_type IS NULL OR order_type = 'goods'", name="ck_orders_load_type_goods"
        ),
        sa.CheckConstraint(
            "order_code IS NULL OR order_code ~ '^FF-[0-9]{6,}$'",
            name="ck_orders_order_code_format",
        ),
        sa.CheckConstraint(
            "order_type <> 'goods' OR load_type IS NOT NULL OR status NOT IN ('cancelled', 'delivered', 'in_transit', 'invoiced', 'open', 'planned', 'routed')",
            name="ck_orders_load_type_required",
        ),
        sa.CheckConstraint(
            "order_type IN ('empty_load_unit', 'goods', 'inspection', 'maintenance', 'transfer', 'washing')",
            name="ck_orders_order_type",
        ),
        sa.CheckConstraint("payer_source IN ('derived', 'manual')", name="ck_orders_payer_source"),
        sa.CheckConstraint(
            "pickup_instruction_visibility IN ('internal', 'print')",
            name="ck_orders_pickup_instruction_visibility",
        ),
        sa.CheckConstraint(
            "po_number IS NULL OR btrim(po_number) <> ''", name="ck_orders_po_number_not_blank"
        ),
        sa.CheckConstraint(
            "source IN ('agent', 'edi', 'email', 'manual', 'template')", name="ck_orders_source"
        ),
        sa.CheckConstraint(
            "status IN ('cancelled', 'delivered', 'draft', 'in_transit', 'invoiced', 'open', 'planned', 'quote', 'quoted', 'received', 'rejected', 'routed')",
            name="ck_orders_status",
        ),
        sa.CheckConstraint(
            "status NOT IN ('cancelled', 'delivered', 'in_transit', 'invoiced', 'open', 'planned', 'routed') OR (delivery_location_id IS NOT NULL AND delivery_earliest_date IS NOT NULL AND delivery_latest_date IS NOT NULL AND delivery_time_type IS NOT NULL)",
            name="ck_orders_confirmed_delivery",
        ),
        sa.CheckConstraint(
            "status NOT IN ('cancelled', 'delivered', 'in_transit', 'invoiced', 'open', 'planned', 'routed') OR (pickup_location_id IS NOT NULL AND pickup_earliest_date IS NOT NULL AND pickup_latest_date IS NOT NULL)",
            name="ck_orders_confirmed_pickup",
        ),
        sa.CheckConstraint(
            "(confirmed_at IS NULL) = (confirmed_snapshot IS NULL)",
            name="ck_orders_confirmed_snapshot",
        ),
        sa.CheckConstraint(
            "(declared_value_cents IS NULL) = (declared_value_currency IS NULL)",
            name="ck_orders_declared_value_currency_given",
        ),
        sa.CheckConstraint(
            "(delivery_earliest_time IS NULL OR delivery_earliest_date IS NOT NULL) AND (delivery_latest_time IS NULL OR delivery_latest_date IS NOT NULL)",
            name="ck_orders_delivery_time_needs_date",
        ),
        sa.CheckConstraint(
            "(pickup_earliest_time IS NULL OR pickup_earliest_date IS NOT NULL) AND (pickup_latest_time IS NULL OR pickup_latest_date IS NOT NULL)",
            name="ck_orders_pickup_time_needs_date",
        ),
        sa.CheckConstraint(
            "caused_by_order_id IS NULL OR caused_by_order_id <> id",
            name="ck_orders_caused_by_not_self",
        ),
        sa.CheckConstraint(
            "copied_from_order_id IS NULL OR copied_from_order_id <> id",
            name="ck_orders_copied_from_not_self",
        ),
        sa.CheckConstraint(
            "declared_value_cents IS NULL OR declared_value_cents >= 0",
            name="ck_orders_declared_value",
        ),
        sa.CheckConstraint(
            "split_from_order_id IS NULL OR split_from_order_id <> id",
            name="ck_orders_split_from_not_self",
        ),
        sa.ForeignKeyConstraint(
            ["caused_by_order_id"],
            ["orders.id"],
            name="fk_orders_caused_by_order_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"], ["users.id"], name="fk_orders_confirmed_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["consignee_customer_id"],
            ["customers.id"],
            name="fk_orders_consignee_customer_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name="fk_orders_contact_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["copied_from_order_id"],
            ["orders.id"],
            name="fk_orders_copied_from_order_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_orders_created_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name="fk_orders_customer_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["delivery_location_id"],
            ["locations.id"],
            name="fk_orders_delivery_location_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payer_customer_id"],
            ["customers.id"],
            name="fk_orders_payer_customer_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pickup_location_id"],
            ["locations.id"],
            name="fk_orders_pickup_location_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipper_customer_id"],
            ["customers.id"],
            name="fk_orders_shipper_customer_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["split_from_order_id"],
            ["orders.id"],
            name="fk_orders_split_from_order_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name="fk_orders_updated_by", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_code", name="uq_orders_order_code"),
    )
    op.create_index("ix_orders_caused_by_order_id", "orders", ["caused_by_order_id"], unique=False)
    op.create_index(
        "ix_orders_consignee_customer_id", "orders", ["consignee_customer_id"], unique=False
    )
    op.create_index("ix_orders_contact_id", "orders", ["contact_id"], unique=False)
    op.create_index(
        "ix_orders_copied_from_order_id", "orders", ["copied_from_order_id"], unique=False
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"], unique=False)
    op.create_index(
        "ix_orders_customer_reference",
        "orders",
        ["customer_id", "customer_reference"],
        unique=False,
    )
    op.create_index(
        "ix_orders_delivery_location_id", "orders", ["delivery_location_id"], unique=False
    )
    op.create_index("ix_orders_payer_customer_id", "orders", ["payer_customer_id"], unique=False)
    op.create_index(
        "ix_orders_pickup_earliest_date", "orders", ["pickup_earliest_date"], unique=False
    )
    op.create_index("ix_orders_pickup_location_id", "orders", ["pickup_location_id"], unique=False)
    op.create_index(
        "ix_orders_shipper_customer_id", "orders", ["shipper_customer_id"], unique=False
    )
    op.create_index(
        "ix_orders_split_from_order_id", "orders", ["split_from_order_id"], unique=False
    )
    op.create_index("ix_orders_status", "orders", ["status"], unique=False)
    op.create_table(
        "holds",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=True),
        sa.Column("carrier_id", sa.UUID(), nullable=True),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("hold_type", sa.String(length=10), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=20), server_default="manual", nullable=False),
        sa.Column("source_ref", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("released_by", sa.UUID(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_holds_reason_not_blank"),
        sa.CheckConstraint(
            "category IN ('compliance', 'credit', 'customer_request', 'customs', 'damage', 'documents', 'insurance', 'other')",
            name="ck_holds_category",
        ),
        sa.CheckConstraint(
            "hold_type IN ('execution', 'invoicing', 'planning')", name="ck_holds_hold_type"
        ),
        sa.CheckConstraint(
            "release_reason IS NULL OR btrim(release_reason) <> ''",
            name="ck_holds_release_reason_not_blank",
        ),
        sa.CheckConstraint(
            "source <> 'manual' OR created_by IS NOT NULL", name="ck_holds_manual_creator"
        ),
        sa.CheckConstraint(
            "source IN ('customs_event', 'deviation', 'manual', 'system')", name="ck_holds_source"
        ),
        sa.CheckConstraint(
            "(released_at IS NULL) = (released_by IS NULL) AND (released_at IS NULL) = (release_reason IS NULL)",
            name="ck_holds_release_complete",
        ),
        sa.CheckConstraint(
            "num_nonnulls(customer_id, carrier_id, order_id) = 1", name="ck_holds_one_target"
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"], ["carriers.id"], name="fk_holds_carrier_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_holds_created_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name="fk_holds_customer_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_holds_order_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["released_by"], ["users.id"], name="fk_holds_released_by", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_holds_carrier_id", "holds", ["carrier_id"], unique=False)
    op.create_index("ix_holds_customer_id", "holds", ["customer_id"], unique=False)
    op.create_index("ix_holds_order_id", "holds", ["order_id"], unique=False)
    op.create_table(
        "order_lines",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.SmallInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("package_type", sa.String(length=30), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("inner_quantity", sa.Integer(), nullable=True),
        sa.Column("inner_package_type", sa.String(length=30), nullable=True),
        sa.Column("pallet_type", sa.String(length=10), nullable=True),
        sa.Column("length_cm", sa.Integer(), nullable=True, comment="Per package, centimetres"),
        sa.Column("width_cm", sa.Integer(), nullable=True, comment="Per package, centimetres"),
        sa.Column("height_cm", sa.Integer(), nullable=True, comment="Per package, centimetres"),
        sa.Column(
            "weight_kg",
            sa.Numeric(precision=10, scale=2),
            nullable=True,
            comment="Gross weight of the whole line, kilograms",
        ),
        sa.Column(
            "volume_m3",
            sa.Numeric(precision=8, scale=3),
            nullable=True,
            comment="Volume of the whole line, cubic metres",
        ),
        sa.Column(
            "declared_ldm",
            sa.Numeric(precision=5, scale=2),
            nullable=True,
            comment="Loading metres of the whole line; overrides the computed value",
        ),
        sa.Column(
            "declared_pallet_places",
            sa.Integer(),
            nullable=True,
            comment="Pallet places of the whole line; overrides the computed value",
        ),
        sa.Column("stackable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("marks", sa.Text(), nullable=True),
        sa.Column("odour_emitting", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("odour_sensitive", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "description IS NULL OR btrim(description) <> ''",
            name="ck_order_lines_description_not_blank",
        ),
        sa.CheckConstraint(
            "inner_package_type IS NULL OR btrim(inner_package_type) <> ''",
            name="ck_order_lines_inner_package_type_not_blank",
        ),
        sa.CheckConstraint(
            "package_type IS NULL OR btrim(package_type) <> ''",
            name="ck_order_lines_package_type_not_blank",
        ),
        sa.CheckConstraint(
            "pallet_type IN ('EUR', 'FIN', 'OTHER')", name="ck_order_lines_pallet_type"
        ),
        sa.CheckConstraint(
            "(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) AND (height_cm IS NULL OR height_cm > 0)",
            name="ck_order_lines_dimensions",
        ),
        sa.CheckConstraint(
            "declared_ldm IS NULL OR declared_ldm > 0", name="ck_order_lines_declared_ldm"
        ),
        sa.CheckConstraint(
            "declared_pallet_places IS NULL OR declared_pallet_places > 0",
            name="ck_order_lines_declared_pallet_places",
        ),
        sa.CheckConstraint(
            "inner_quantity IS NULL OR inner_quantity > 0", name="ck_order_lines_inner_quantity"
        ),
        sa.CheckConstraint("line_no >= 1", name="ck_order_lines_line_no"),
        sa.CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_order_lines_quantity"),
        sa.CheckConstraint("volume_m3 IS NULL OR volume_m3 > 0", name="ck_order_lines_volume"),
        sa.CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="ck_order_lines_weight"),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_order_lines_order_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "id", name="uq_order_lines_order_id_id"),
        sa.UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_line_no"),
    )
    op.create_table(
        "temperature_requirements",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("temp_setpoint_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("temp_min_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("temp_max_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("temp_tolerance_min", sa.Integer(), nullable=True),
        sa.Column(
            "precool_required", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("gdp", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(temp_min_c IS NULL OR temp_setpoint_c IS NULL OR temp_setpoint_c >= temp_min_c) AND (temp_max_c IS NULL OR temp_setpoint_c IS NULL OR temp_setpoint_c <= temp_max_c)",
            name="ck_temperature_requirements_setpoint_in_range",
        ),
        sa.CheckConstraint(
            "num_nonnulls(temp_setpoint_c, temp_min_c, temp_max_c) >= 1",
            name="ck_temperature_requirements_any_value",
        ),
        sa.CheckConstraint(
            "temp_min_c IS NULL OR temp_max_c IS NULL OR temp_min_c <= temp_max_c",
            name="ck_temperature_requirements_min_max",
        ),
        sa.CheckConstraint(
            "temp_tolerance_min IS NULL OR temp_tolerance_min >= 0",
            name="ck_temperature_requirements_tolerance",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_temperature_requirements_order_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", name="uq_temperature_requirements_order_id"),
    )
    op.create_table(
        "dangerous_goods",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("order_line_id", sa.UUID(), nullable=True),
        sa.Column("un_number", sa.String(length=4), nullable=True),
        sa.Column("proper_shipping_name", sa.String(length=300), nullable=True),
        sa.Column("hazard_class", sa.String(length=3), nullable=True),
        sa.Column(
            "subsidiary_hazards",
            postgresql.ARRAY(sa.String(length=3)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("packing_group", sa.String(length=3), nullable=True),
        sa.Column("package_count", sa.Integer(), nullable=True),
        sa.Column("package_type", sa.String(length=50), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("quantity_unit", sa.String(length=2), nullable=True),
        sa.Column("transport_category", sa.SmallInteger(), nullable=True),
        sa.Column("tunnel_code", sa.String(length=20), nullable=True),
        sa.Column(
            "environmentally_hazardous",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "limited_quantity", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "excepted_quantity", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "hazard_class IN ('1', '2', '3', '4.1', '4.2', '4.3', '5.1', '5.2', '6.1', '6.2', '7', '8', '9')",
            name="ck_dangerous_goods_hazard_class",
        ),
        sa.CheckConstraint(
            "package_type IS NULL OR btrim(package_type) <> ''",
            name="ck_dangerous_goods_package_type_not_blank",
        ),
        sa.CheckConstraint(
            "packing_group IN ('I', 'II', 'III')", name="ck_dangerous_goods_packing_group"
        ),
        sa.CheckConstraint(
            "proper_shipping_name IS NULL OR btrim(proper_shipping_name) <> ''",
            name="ck_dangerous_goods_name_not_blank",
        ),
        sa.CheckConstraint("quantity_unit IN ('kg', 'l')", name="ck_dangerous_goods_quantity_unit"),
        sa.CheckConstraint(
            "subsidiary_hazards::varchar[] <@ ARRAY['1', '2', '3', '4.1', '4.2', '4.3', '5.1', '5.2', '6.1', '6.2', '7', '8', '9']::varchar[]",
            name="ck_dangerous_goods_subsidiary_hazards",
        ),
        sa.CheckConstraint(
            "tunnel_code IS NULL OR btrim(tunnel_code) <> ''",
            name="ck_dangerous_goods_tunnel_code_not_blank",
        ),
        sa.CheckConstraint(
            "un_number IS NULL OR un_number ~ '^[0-9]{4}$'", name="ck_dangerous_goods_un_number"
        ),
        sa.CheckConstraint(
            "NOT (limited_quantity AND excepted_quantity)", name="ck_dangerous_goods_lq_eq"
        ),
        sa.CheckConstraint(
            "package_count IS NULL OR package_count > 0", name="ck_dangerous_goods_package_count"
        ),
        sa.CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_dangerous_goods_quantity"),
        sa.CheckConstraint(
            "transport_category IN (0, 1, 2, 3, 4)", name="ck_dangerous_goods_transport_category"
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "order_line_id"],
            ["order_lines.order_id", "order_lines.id"],
            name="fk_dangerous_goods_order_line",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_dangerous_goods_order_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dangerous_goods_order_id", "dangerous_goods", ["order_id"], unique=False)
    op.add_column(
        "customers", sa.Column("default_delivery_time_type", sa.String(length=20), nullable=True)
    )
    op.add_column(
        "customers",
        sa.Column("po_required", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "customers",
        sa.Column("is_occasional", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        "ck_customers_default_delivery_time_type",
        "customers",
        "default_delivery_time_type IN ('ETA', 'FIX', 'TERMIN', 'TO_BE_AGREED')",
    )

    _create_triggers()


def downgrade() -> None:
    _refuse_downgrade_with_data()
    _drop_triggers()
    op.drop_constraint("ck_customers_default_delivery_time_type", "customers", type_="check")
    op.drop_column("customers", "is_occasional")
    op.drop_column("customers", "po_required")
    op.drop_column("customers", "default_delivery_time_type")
    op.drop_index("ix_dangerous_goods_order_id", table_name="dangerous_goods")
    op.drop_table("dangerous_goods")
    op.drop_table("temperature_requirements")
    op.drop_table("order_lines")
    op.drop_index("ix_holds_order_id", table_name="holds")
    op.drop_index("ix_holds_customer_id", table_name="holds")
    op.drop_index("ix_holds_carrier_id", table_name="holds")
    op.drop_table("holds")
    op.drop_index("ix_orders_status", table_name="orders")
    op.drop_index("ix_orders_split_from_order_id", table_name="orders")
    op.drop_index("ix_orders_shipper_customer_id", table_name="orders")
    op.drop_index("ix_orders_pickup_location_id", table_name="orders")
    op.drop_index("ix_orders_pickup_earliest_date", table_name="orders")
    op.drop_index("ix_orders_payer_customer_id", table_name="orders")
    op.drop_index("ix_orders_delivery_location_id", table_name="orders")
    op.drop_index("ix_orders_customer_reference", table_name="orders")
    op.drop_index("ix_orders_customer_id", table_name="orders")
    op.drop_index("ix_orders_copied_from_order_id", table_name="orders")
    op.drop_index("ix_orders_contact_id", table_name="orders")
    op.drop_index("ix_orders_consignee_customer_id", table_name="orders")
    op.drop_index("ix_orders_caused_by_order_id", table_name="orders")
    op.drop_table("orders")
    op.drop_index("ix_audit_log_request_id", table_name="audit_log")
    op.drop_index("ix_audit_log_entity", table_name="audit_log")
    op.drop_table("audit_log")
    op.drop_table("order_code_counters")
