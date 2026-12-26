"""events, responsibilities and appointments

2C-2a-2 (D16, D59, D82, D99, D117-D120, D145, D151, I110; approved by Toni 25.12.2026). Does not
edit earlier revisions.

Schema:
- handling_events: what was done to an order at a Node; append-only, reversed by a counter entry
- trip_responsibilities: who is responsible for a trip, one open period at most
- node_appointments: booked time slots, one in force per Node
- holds: the targets trip and job
- nodes: the instruction fields (D99); locations.nickname (D145)
- orders: tail_lift becomes pickup_tail_lift and delivery_tail_lift, an old "yes" going to both
  (I110, D151); delivery_notice_required

Triggers (rule 9): a planned handling, and the place and type of its Node, stay while an event
that is not reversed stands on it, and
an actual time or actual km is emptied only with a change log row that tells why, written in the
same transaction (checked at commit).

The downgrade is refused while it would lose any of this.

Revision ID: a40171232e09
Revises: 2c8288fbd26c
Create Date: 2026-12-26 21:58:30.930627
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a40171232e09"
down_revision: str | None = "2c8288fbd26c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_INTEGRITY = "USING ERRCODE = 'integrity_constraint_violation'"
_RESTRICT = "USING ERRCODE = 'restrict_violation'"

# An emptied actual value needs its change log row by the end of the transaction. Columns come as
# trigger arguments after the entity type.
_ACTUAL_VALUES = """
    DECLARE
        col text;
    BEGIN
        FOREACH col IN ARRAY TG_ARGV[1:] LOOP
            IF to_jsonb(OLD) -> col <> 'null'::jsonb AND to_jsonb(NEW) -> col = 'null'::jsonb
                AND NOT EXISTS (
                    SELECT 1 FROM audit_log
                    WHERE entity_type = TG_ARGV[0] AND entity_id = OLD.id AND field = col
                        AND reason IS NOT NULL AND changed_at >= transaction_timestamp())
            THEN
                RAISE EXCEPTION '% % keeps its %: emptying it needs a reason in the change log',
                    TG_ARGV[0], OLD.id, col USING ERRCODE = 'integrity_constraint_violation';
            END IF;
        END LOOP;
        RETURN NULL;
    END;
"""

_TYPES_OF_ACTION = """(
    (OLD.action = 'load' AND e.event_type IN ('iop', 'load', 'precool_confirmed'))
    OR (OLD.action = 'unload' AND e.event_type IN ('unload', 'iod', 'pod')))"""

# (name, table, event, function body), all BEFORE and per row
_TRIGGERS = (
    (
        "handling_events_append_only",
        "handling_events",
        "UPDATE OR DELETE",
        f"""
        BEGIN
            RAISE EXCEPTION 'a handling event is reversed, not changed or deleted' {_INTEGRITY};
        END;
        """,
    ),
    (
        "handling_events_insert_guard",
        "handling_events",
        "INSERT",
        f"""
        BEGIN
            IF NEW.reversal_of_id IS NOT NULL THEN
                IF NOT EXISTS (
                    SELECT 1 FROM handling_events
                    WHERE id = NEW.reversal_of_id AND reversal_of_id IS NULL
                        AND event_type = NEW.event_type AND order_id = NEW.order_id
                        AND node_id = NEW.node_id AND trip_id = NEW.trip_id)
                THEN
                    RAISE EXCEPTION 'a reversal repeats the event % it reverses',
                        NEW.reversal_of_id {_INTEGRITY};
                END IF;
            ELSE
                -- The lock makes a concurrent removal of the planned handling wait and see this row.
                PERFORM 1 FROM order_nodes
                WHERE order_id = NEW.order_id AND node_id = NEW.node_id
                    AND trip_id = NEW.trip_id
                    AND action = CASE WHEN NEW.event_type IN ('iop', 'load', 'precool_confirmed')
                        THEN 'load' ELSE 'unload' END
                FOR SHARE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'order % has no planned handling for % at node %',
                        NEW.order_id, NEW.event_type, NEW.node_id {_INTEGRITY};
                END IF;
                PERFORM 1 FROM nodes WHERE id = NEW.node_id FOR SHARE;  -- likewise its place
            END IF;
            IF EXISTS (
                SELECT 1 FROM unnest(NEW.derived_from_ids) AS source_id
                WHERE NOT EXISTS (
                    SELECT 1 FROM handling_events
                    WHERE id = source_id AND event_type = NEW.event_type
                        AND order_id = NEW.order_id AND node_id = NEW.node_id
                        AND trip_id = NEW.trip_id))
            THEN
                RAISE EXCEPTION 'a derived event follows from events of the same handling'
                    {_INTEGRITY};
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "order_nodes_event_guard",
        "order_nodes",
        "UPDATE OR DELETE",
        f"""
        BEGIN
            IF (TG_OP = 'DELETE' OR NEW.order_id <> OLD.order_id OR NEW.node_id <> OLD.node_id
                    OR NEW.trip_id <> OLD.trip_id OR NEW.action <> OLD.action)
                AND EXISTS (
                    SELECT 1 FROM handling_events e
                    WHERE e.order_id = OLD.order_id AND e.node_id = OLD.node_id
                        AND e.trip_id = OLD.trip_id AND e.reversal_of_id IS NULL
                        AND {_TYPES_OF_ACTION}
                        AND NOT EXISTS (
                            SELECT 1 FROM handling_events r WHERE r.reversal_of_id = e.id))
            THEN
                RAISE EXCEPTION 'the handling of order % at node % is realised and stays',
                    OLD.order_id, OLD.node_id {_RESTRICT};
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        """,
    ),
    (
        "nodes_event_guard",
        "nodes",
        "UPDATE",
        f"""
        BEGIN
            IF (NEW.location_id IS DISTINCT FROM OLD.location_id OR NEW.node_type <> OLD.node_type)
                AND EXISTS (
                    SELECT 1 FROM handling_events e
                    WHERE e.node_id = OLD.id AND e.reversal_of_id IS NULL
                        AND NOT EXISTS (
                            SELECT 1 FROM handling_events r WHERE r.reversal_of_id = e.id))
            THEN
                RAISE EXCEPTION 'node % has handling events and keeps its place and type', OLD.id
                    {_RESTRICT};
            END IF;
            IF NEW.location_id IS DISTINCT FROM OLD.location_id AND EXISTS (
                SELECT 1 FROM node_appointments
                WHERE node_id = OLD.id AND status <> 'cancelled')
            THEN
                RAISE EXCEPTION 'node % has a booking: cancel it before moving the node', OLD.id
                    {_RESTRICT};
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "trip_responsibilities_history",
        "trip_responsibilities",
        "UPDATE OR DELETE",
        f"""
        DECLARE
            end_columns text[] := ARRAY['ended_at', 'ended_by', 'end_reason'];
        BEGIN
            IF TG_OP = 'DELETE' THEN
                -- Goes with a deleted draft; the trip is gone already when the delete cascades.
                IF EXISTS (SELECT 1 FROM trips WHERE id = OLD.trip_id AND status <> 'draft') THEN
                    RAISE EXCEPTION 'a period of responsibility is ended, not deleted' {_RESTRICT};
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.ended_at IS NOT NULL
                OR (to_jsonb(NEW) - end_columns) IS DISTINCT FROM (to_jsonb(OLD) - end_columns)
            THEN
                RAISE EXCEPTION 'only the end of an open period of responsibility can change'
                    {_INTEGRITY};
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "node_appointments_history",
        "node_appointments",
        "UPDATE OR DELETE",
        f"""
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'a booking is cancelled, not deleted' {_RESTRICT};
            END IF;
            IF OLD.status = 'cancelled' OR NEW.node_id <> OLD.node_id
                OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at
                OR (OLD.status = 'booked' AND (NEW.status = 'requested'
                    OR NEW.slot_start IS DISTINCT FROM OLD.slot_start
                    OR NEW.slot_end IS DISTINCT FROM OLD.slot_end))
            THEN
                RAISE EXCEPTION 'a booking is moved by cancelling it and making a new one'
                    {_INTEGRITY};
            END IF;
            RETURN NEW;
        END;
        """,
    ),
)

_NO_TRUNCATE = ("handling_events", "trip_responsibilities", "node_appointments")


def _create_function(name: str, body: str) -> None:
    op.execute(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $fn$ {body} $fn$")


def _create_triggers() -> None:
    for name, table, event, body in _TRIGGERS:
        _create_function(name, body)
        op.execute(
            f"CREATE TRIGGER trg_{name} BEFORE {event} ON {table}"
            f" FOR EACH ROW EXECUTE FUNCTION {name}()"
        )
    for table in _NO_TRUNCATE:
        name = f"{table}_no_truncate"
        _create_function(
            name,
            f"BEGIN RAISE EXCEPTION '{table} is not truncated: its history stays' {_RESTRICT}; END;",
        )
        op.execute(
            f"CREATE TRIGGER trg_{name} BEFORE TRUNCATE ON {table}"
            f" FOR EACH STATEMENT EXECUTE FUNCTION {name}()"
        )
    _create_function("actual_values_stay", _ACTUAL_VALUES)
    for table, entity, columns in (
        ("nodes", "node", "'actual_arrival_at', 'actual_departure_at'"),
        ("legs", "leg", "'departed_at', 'arrived_at', 'actual_km'"),
    ):
        op.execute(
            f"CREATE CONSTRAINT TRIGGER trg_{table}_actual_values_stay AFTER UPDATE ON {table}"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW"
            f" EXECUTE FUNCTION actual_values_stay('{entity}', {columns})"
        )


def _drop_triggers() -> None:
    for table in ("legs", "nodes"):
        op.execute(f"DROP TRIGGER trg_{table}_actual_values_stay ON {table}")
    op.execute("DROP FUNCTION actual_values_stay()")
    for table in _NO_TRUNCATE:
        op.execute(f"DROP TRIGGER trg_{table}_no_truncate ON {table}")
        op.execute(f"DROP FUNCTION {table}_no_truncate()")
    for name, table, _event, _body in reversed(_TRIGGERS):
        op.execute(f"DROP TRIGGER trg_{name} ON {table}")
        op.execute(f"DROP FUNCTION {name}()")


# (what the downgrade would lose, the rows that have it)
_LOST = (
    ("handling events", "handling_events"),
    ("periods of responsibility", "trip_responsibilities"),
    ("bookings", "node_appointments"),
    ("holds on trips or jobs", "holds WHERE trip_id IS NOT NULL OR job_id IS NOT NULL"),
    ("place nicknames", "locations WHERE nickname IS NOT NULL"),
    (
        "node instructions",
        "nodes WHERE num_nonnulls(parking_spot, cooling_unit_on, temp_setpoint_c,"
        " loading_temp_max_c, notice_channel) > 0",
    ),
    (
        "separate tail lifts or delivery notices",
        "orders WHERE pickup_tail_lift <> delivery_tail_lift OR delivery_notice_required",
    ),
)


def _refuse_downgrade_with_data() -> None:
    checks = "".join(
        f"IF EXISTS (SELECT 1 FROM {rows}) THEN"
        f" RAISE EXCEPTION 'downgrade refused: {what} exist' {_RESTRICT}; END IF; "
        for what, rows in _LOST
    )
    op.execute(f"DO $guard$ BEGIN {checks} END $guard$")


def upgrade() -> None:
    op.create_table(
        "node_appointments",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("node_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="requested", nullable=False),
        sa.Column("slot_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("slot_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("booking_ref", sa.String(length=100), nullable=True),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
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
        sa.Column("cancelled_by", sa.UUID(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL) AND (cancelled_at IS NULL) = (cancelled_by IS NULL) AND (cancelled_at IS NULL) = (cancel_reason IS NULL)",
            name="ck_node_appointments_cancel_complete",
        ),
        sa.CheckConstraint(
            "booking_ref IS NULL OR btrim(booking_ref) <> ''",
            name="ck_node_appointments_booking_ref",
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR btrim(cancel_reason) <> ''",
            name="ck_node_appointments_cancel_reason",
        ),
        sa.CheckConstraint(
            "channel IN ('api', 'email', 'phone', 'portal')", name="ck_node_appointments_channel"
        ),
        sa.CheckConstraint(
            "status <> 'booked' OR (slot_start IS NOT NULL AND booking_ref IS NOT NULL)",
            name="ck_node_appointments_booked",
        ),
        sa.CheckConstraint(
            "status IN ('booked', 'cancelled', 'requested')", name="ck_node_appointments_status"
        ),
        sa.CheckConstraint(
            "(slot_start IS NULL) = (slot_end IS NULL) AND (slot_start IS NULL OR slot_start <= slot_end)",
            name="ck_node_appointments_slot",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["users.id"],
            name="fk_node_appointments_cancelled_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_node_appointments_created_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["node_id"], ["nodes.id"], name="fk_node_appointments_node_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_node_appointments_node_id", "node_appointments", ["node_id"], unique=False)
    op.create_index(
        "uq_node_appointments_in_force",
        "node_appointments",
        ["node_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
    )
    op.create_table(
        "handling_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("node_id", sa.UUID(), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("pallet_type", sa.String(length=20), nullable=True),
        sa.Column("pallets_exchanged", sa.Integer(), nullable=True),
        sa.Column("pallets_not_exchanged", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=10), server_default="manual", nullable=False),
        sa.Column(
            "derived_from_ids",
            postgresql.ARRAY(sa.UUID()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("reversal_of_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(source = 'derived') = (cardinality(derived_from_ids) > 0)",
            name="ck_handling_events_derived_from",
        ),
        sa.CheckConstraint(
            "event_type IN ('iod', 'iop', 'load', 'pod', 'precool_confirmed', 'unload')",
            name="ck_handling_events_event_type",
        ),
        sa.CheckConstraint(
            "event_type IN ('load', 'unload') OR num_nonnulls(quantity, pallet_type, pallets_exchanged, pallets_not_exchanged) = 0",
            name="ck_handling_events_counts_when_moved",
        ),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''", name="ck_handling_events_note_not_blank"
        ),
        sa.CheckConstraint(
            "pallet_type IN ('EUR', 'FIN', 'OTHER')", name="ck_handling_events_pallet_type"
        ),
        sa.CheckConstraint(
            "reversal_of_id IS NULL OR source = 'derived' OR note IS NOT NULL",
            name="ck_handling_events_reversal_reason",
        ),
        sa.CheckConstraint(
            "source <> 'manual' OR created_by IS NOT NULL", name="ck_handling_events_manual_creator"
        ),
        sa.CheckConstraint(
            "source IN ('derived', 'driver', 'manual')", name="ck_handling_events_source"
        ),
        sa.CheckConstraint(
            "(pallets_exchanged IS NULL OR pallets_exchanged >= 0) AND (pallets_not_exchanged IS NULL OR pallets_not_exchanged >= 0) AND (num_nonnulls(pallets_exchanged, pallets_not_exchanged) = 0 OR pallet_type IS NOT NULL)",
            name="ck_handling_events_pallets",
        ),
        sa.CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_handling_events_quantity"),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_handling_events_created_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["node_id"], ["nodes.id"], name="fk_handling_events_node_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_handling_events_order_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["reversal_of_id"],
            ["handling_events.id"],
            name="fk_handling_events_reversal_of_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name="fk_handling_events_trip_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reversal_of_id", name="uq_handling_events_reversal_of_id"),
    )
    op.create_index("ix_handling_events_node_id", "handling_events", ["node_id"], unique=False)
    op.create_index("ix_handling_events_order_id", "handling_events", ["order_id"], unique=False)
    op.create_index("ix_handling_events_trip_id", "handling_events", ["trip_id"], unique=False)
    op.create_table(
        "trip_responsibilities",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_by", sa.UUID(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.UUID(), nullable=True),
        sa.Column("end_reason", sa.String(length=20), nullable=True),
        sa.CheckConstraint(
            "end_reason IN ('handback', 'taken_over', 'trip_cancelled', 'trip_closed')",
            name="ck_trip_responsibilities_end_reason",
        ),
        sa.CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL) AND (ended_at IS NULL) = (ended_by IS NULL)",
            name="ck_trip_responsibilities_end_complete",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_trip_responsibilities_period"
        ),
        sa.ForeignKeyConstraint(
            ["ended_by"],
            ["users.id"],
            name="fk_trip_responsibilities_ended_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["users.id"],
            name="fk_trip_responsibilities_started_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name="fk_trip_responsibilities_trip_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_trip_responsibilities_user_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_trip_responsibilities_trip_id", "trip_responsibilities", ["trip_id"], unique=False
    )
    op.create_index(
        "ix_trip_responsibilities_user_id", "trip_responsibilities", ["user_id"], unique=False
    )
    op.create_index(
        "uq_trip_responsibilities_open",
        "trip_responsibilities",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.add_column("holds", sa.Column("trip_id", sa.UUID(), nullable=True))
    op.add_column("holds", sa.Column("job_id", sa.UUID(), nullable=True))
    op.create_index("ix_holds_job_id", "holds", ["job_id"], unique=False)
    op.create_index("ix_holds_trip_id", "holds", ["trip_id"], unique=False)
    op.create_foreign_key(
        "fk_holds_job_id", "holds", "jobs", ["job_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_holds_trip_id", "holds", "trips", ["trip_id"], ["id"], ondelete="RESTRICT"
    )
    op.add_column("locations", sa.Column("nickname", sa.String(length=100), nullable=True))
    op.add_column("nodes", sa.Column("parking_spot", sa.String(length=100), nullable=True))
    op.add_column("nodes", sa.Column("cooling_unit_on", sa.Boolean(), nullable=True))
    op.add_column(
        "nodes", sa.Column("temp_setpoint_c", sa.Numeric(precision=4, scale=1), nullable=True)
    )
    op.add_column(
        "nodes", sa.Column("loading_temp_max_c", sa.Numeric(precision=4, scale=1), nullable=True)
    )
    op.add_column("nodes", sa.Column("notice_channel", sa.String(length=10), nullable=True))
    op.add_column("nodes", sa.Column("notice_phone", sa.String(length=30), nullable=True))
    op.add_column("nodes", sa.Column("notice_when", sa.String(length=100), nullable=True))
    op.add_column(
        "orders",
        sa.Column(
            "pickup_tail_lift", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "orders",
        sa.Column(
            "delivery_tail_lift", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "orders",
        sa.Column(
            "delivery_notice_required",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    # I110: the old answer did not say where; "yes" at both ends is the safe reading.
    op.execute(
        "UPDATE orders SET pickup_tail_lift = true, delivery_tail_lift = true WHERE tail_lift"
    )
    op.drop_column("orders", "tail_lift")
    op.create_check_constraint(
        "ck_locations_nickname_not_blank", "locations", "nickname IS NULL OR btrim(nickname) <> ''"
    )
    op.create_check_constraint(
        "ck_nodes_parking_spot_not_blank",
        "nodes",
        "parking_spot IS NULL OR btrim(parking_spot) <> ''",
    )
    op.create_check_constraint(
        "ck_nodes_notice_channel", "nodes", "notice_channel IN ('call', 'sms', 'whatsapp')"
    )
    op.create_check_constraint(
        "ck_nodes_notice_channel_given",
        "nodes",
        "notice_channel IS NOT NULL OR (notice_phone IS NULL AND notice_when IS NULL)",
    )
    op.create_check_constraint(
        "ck_nodes_notice_phone_not_blank",
        "nodes",
        "notice_phone IS NULL OR btrim(notice_phone) <> ''",
    )
    op.create_check_constraint(
        "ck_nodes_notice_when_not_blank", "nodes", "notice_when IS NULL OR btrim(notice_when) <> ''"
    )
    op.drop_constraint("ck_holds_one_target", "holds", type_="check")
    op.create_check_constraint(
        "ck_holds_one_target",
        "holds",
        "num_nonnulls(customer_id, carrier_id, order_id, trip_id, job_id) = 1",
    )
    _create_triggers()


def downgrade() -> None:
    _refuse_downgrade_with_data()
    _drop_triggers()
    op.drop_constraint("ck_holds_one_target", "holds", type_="check")
    op.add_column(
        "orders",
        sa.Column("tail_lift", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("UPDATE orders SET tail_lift = true WHERE pickup_tail_lift")
    op.drop_column("orders", "delivery_notice_required")
    op.drop_column("orders", "delivery_tail_lift")
    op.drop_column("orders", "pickup_tail_lift")
    op.drop_column("nodes", "notice_when")
    op.drop_column("nodes", "notice_phone")
    op.drop_column("nodes", "notice_channel")
    op.drop_column("nodes", "loading_temp_max_c")
    op.drop_column("nodes", "temp_setpoint_c")
    op.drop_column("nodes", "cooling_unit_on")
    op.drop_column("nodes", "parking_spot")
    op.drop_column("locations", "nickname")
    op.drop_constraint("fk_holds_trip_id", "holds", type_="foreignkey")
    op.drop_constraint("fk_holds_job_id", "holds", type_="foreignkey")
    op.drop_index("ix_holds_trip_id", table_name="holds")
    op.drop_index("ix_holds_job_id", table_name="holds")
    op.drop_column("holds", "job_id")
    op.drop_column("holds", "trip_id")
    op.create_check_constraint(
        "ck_holds_one_target", "holds", "num_nonnulls(customer_id, carrier_id, order_id) = 1"
    )
    op.drop_index(
        "uq_trip_responsibilities_open",
        table_name="trip_responsibilities",
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.drop_index("ix_trip_responsibilities_user_id", table_name="trip_responsibilities")
    op.drop_index("ix_trip_responsibilities_trip_id", table_name="trip_responsibilities")
    op.drop_table("trip_responsibilities")
    op.drop_index("ix_handling_events_trip_id", table_name="handling_events")
    op.drop_index("ix_handling_events_order_id", table_name="handling_events")
    op.drop_index("ix_handling_events_node_id", table_name="handling_events")
    op.drop_table("handling_events")
    op.drop_index(
        "uq_node_appointments_in_force",
        table_name="node_appointments",
        postgresql_where=sa.text("status <> 'cancelled'"),
    )
    op.drop_index("ix_node_appointments_node_id", table_name="node_appointments")
    op.drop_table("node_appointments")
