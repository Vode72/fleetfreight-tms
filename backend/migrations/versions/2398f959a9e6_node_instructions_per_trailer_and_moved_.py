"""node instructions per trailer and moved bookings

Toni's decisions of 27.12.2026 (D71, D99, D120). Does not edit earlier revisions.

- node_trips: the parking spot and the cooling unit of one trailer at a Node, and
  node_trip_temperatures: its temperatures per compartment. The columns on nodes go: they could
  not tell apart an empty trailer left and a loaded one fetched, or two temperatures.
- node_appointments.replaces_id: a moved booking points at the old one, which stays booked until
  the new one is confirmed. So one booked row and one request may stand side by side.

Nothing has written the old node columns yet (no API), so the upgrade refuses values in them
instead of guessing their trailer. The downgrade is refused while it would lose data.

Revision ID: 2398f959a9e6
Revises: a40171232e09
Create Date: 2026-12-27 09:20:38.752550
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2398f959a9e6"
down_revision: str | None = "a40171232e09"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INTEGRITY = "USING ERRCODE = 'integrity_constraint_violation'"
_RESTRICT = "USING ERRCODE = 'restrict_violation'"


def _history(extra: str) -> str:
    """The function of a40171232e09, with `extra` columns that do not change either."""
    return f"""
    CREATE OR REPLACE FUNCTION node_appointments_history() RETURNS trigger
    LANGUAGE plpgsql AS $fn$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'a booking is cancelled, not deleted' {_RESTRICT};
        END IF;
        IF OLD.status = 'cancelled' OR NEW.node_id <> OLD.node_id
            OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at{extra}
            OR (OLD.status = 'booked' AND (NEW.status = 'requested'
                OR NEW.slot_start IS DISTINCT FROM OLD.slot_start
                OR NEW.slot_end IS DISTINCT FROM OLD.slot_end))
        THEN
            RAISE EXCEPTION 'a booking is moved by cancelling it and making a new one'
                {_INTEGRITY};
        END IF;
        RETURN NEW;
    END;
    $fn$
    """


# The lock on the Node makes two bookings of one Node wait for each other.
_INSERT_GUARD = f"""
    CREATE FUNCTION node_appointments_insert_guard() RETURNS trigger
    LANGUAGE plpgsql AS $fn$
    DECLARE
        booked uuid;
    BEGIN
        PERFORM 1 FROM nodes WHERE id = NEW.node_id FOR NO KEY UPDATE;
        IF NEW.replaces_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM node_appointments
            WHERE id = NEW.replaces_id AND node_id = NEW.node_id)
        THEN
            RAISE EXCEPTION 'a booking replaces a booking of the same node' {_INTEGRITY};
        END IF;
        IF NEW.status = 'cancelled' THEN
            RETURN NEW;
        END IF;
        IF EXISTS (
            SELECT 1 FROM node_appointments
            WHERE node_id = NEW.node_id AND status = 'requested')
        THEN
            RAISE EXCEPTION 'node % has an open request: confirm or cancel it first', NEW.node_id
                {_INTEGRITY};
        END IF;
        SELECT id INTO booked FROM node_appointments
        WHERE node_id = NEW.node_id AND status = 'booked';
        IF booked IS NOT NULL AND NEW.replaces_id IS DISTINCT FROM booked THEN
            RAISE EXCEPTION 'node % is booked: a new request replaces the booking', NEW.node_id
                {_INTEGRITY};
        END IF;
        RETURN NEW;
    END;
    $fn$
"""


def _refuse(action: str, checks: tuple[tuple[str, str], ...]) -> None:
    body = "".join(
        f"IF EXISTS (SELECT 1 FROM {rows}) THEN"
        f" RAISE EXCEPTION '{action} refused: {what} exist' {_RESTRICT}; END IF; "
        for what, rows in checks
    )
    op.execute(f"DO $guard$ BEGIN {body} END $guard$")


def upgrade() -> None:
    _refuse(
        "upgrade",
        (
            (
                "node instructions without a trailer",
                "nodes WHERE num_nonnulls(parking_spot, cooling_unit_on, temp_setpoint_c,"
                " loading_temp_max_c) > 0",
            ),
        ),
    )
    op.drop_constraint("ck_nodes_parking_spot_not_blank", "nodes", type_="check")
    for column in ("parking_spot", "cooling_unit_on", "temp_setpoint_c", "loading_temp_max_c"):
        op.drop_column("nodes", column)

    op.create_table(
        "node_trips",
        sa.Column("node_id", sa.UUID(), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("parking_spot", sa.String(length=100), nullable=True),
        sa.Column("cooling_unit_on", sa.Boolean(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "parking_spot IS NULL OR btrim(parking_spot) <> ''",
            name="ck_node_trips_parking_spot_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["node_id"], ["nodes.id"], name="fk_node_trips_node_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name="fk_node_trips_trip_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("node_id", "trip_id"),
    )
    op.create_index("ix_node_trips_trip_id", "node_trips", ["trip_id"])
    op.create_table(
        "node_trip_temperatures",
        sa.Column("node_id", sa.UUID(), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("compartment_number", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("temp_setpoint_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("loading_temp_max_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("compartment_number >= 1", name="ck_node_trip_temperatures_compartment"),
        sa.CheckConstraint(
            "num_nonnulls(temp_setpoint_c, loading_temp_max_c) > 0",
            name="ck_node_trip_temperatures_given",
        ),
        sa.ForeignKeyConstraint(
            ["node_id", "trip_id"],
            ["node_trips.node_id", "node_trips.trip_id"],
            name="fk_node_trip_temperatures_node_trip",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("node_id", "trip_id", "compartment_number"),
    )

    op.add_column("node_appointments", sa.Column("replaces_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_node_appointments_replaces_id",
        "node_appointments",
        "node_appointments",
        ["replaces_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_node_appointments_replaces_other", "node_appointments", "replaces_id <> id"
    )
    op.create_index("ix_node_appointments_replaces_id", "node_appointments", ["replaces_id"])
    op.drop_index("uq_node_appointments_in_force", table_name="node_appointments")
    for status in ("booked", "requested"):
        op.create_index(
            f"uq_node_appointments_{status}",
            "node_appointments",
            ["node_id"],
            unique=True,
            postgresql_where=sa.text(f"status = '{status}'"),
        )
    op.execute(_history(" OR NEW.replaces_id IS DISTINCT FROM OLD.replaces_id"))
    op.execute(_INSERT_GUARD)
    op.execute(
        "CREATE TRIGGER trg_node_appointments_insert_guard BEFORE INSERT ON node_appointments"
        " FOR EACH ROW EXECUTE FUNCTION node_appointments_insert_guard()"
    )


def downgrade() -> None:
    _refuse(
        "downgrade",
        (
            ("trailer instructions", "node_trips"),
            ("moved bookings", "node_appointments WHERE replaces_id IS NOT NULL"),
        ),
    )
    op.execute("DROP TRIGGER trg_node_appointments_insert_guard ON node_appointments")
    op.execute("DROP FUNCTION node_appointments_insert_guard()")
    op.execute(_history(""))
    for status in ("requested", "booked"):
        op.drop_index(f"uq_node_appointments_{status}", table_name="node_appointments")
    # Two rows in force always have a replaces_id, so they were refused above.
    op.create_index(
        "uq_node_appointments_in_force",
        "node_appointments",
        ["node_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
    )
    op.drop_index("ix_node_appointments_replaces_id", table_name="node_appointments")
    op.drop_constraint("ck_node_appointments_replaces_other", "node_appointments", type_="check")
    op.drop_constraint("fk_node_appointments_replaces_id", "node_appointments", type_="foreignkey")
    op.drop_column("node_appointments", "replaces_id")

    op.drop_table("node_trip_temperatures")
    op.drop_index("ix_node_trips_trip_id", table_name="node_trips")
    op.drop_table("node_trips")
    op.add_column("nodes", sa.Column("parking_spot", sa.String(length=100), nullable=True))
    op.add_column("nodes", sa.Column("cooling_unit_on", sa.Boolean(), nullable=True))
    for column in ("temp_setpoint_c", "loading_temp_max_c"):
        op.add_column("nodes", sa.Column(column, sa.Numeric(precision=4, scale=1), nullable=True))
    op.create_check_constraint(
        "ck_nodes_parking_spot_not_blank",
        "nodes",
        "parking_spot IS NULL OR btrim(parking_spot) <> ''",
    )
