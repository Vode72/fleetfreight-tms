"""trips, nodes, legs and jobs

2C-2a-1 (D13, D53-D55, D71, D78, D133, D134, D146, D151; approved by Toni 25.12.2026). Does not
edit earlier revisions.

Schema:
- trip_code_counters: the gapless series TR-000001; a trigger lets the number only grow
- round_trips, trips: a trip follows its load unit; its code exists from the first confirmation
- jobs, job_drivers: one truck's work with its price lock, and the drivers one at a time
- nodes, legs, leg_trips, order_nodes: physical stops, movements between them, and the trips and
  orders they serve

Triggers (rule 9): only a draft trip is deleted, a trip keeps its code, and a visited Node or a
driven leg is neither deleted nor rerouted nor taken off its Job or trip. A leg is realised by its
own departure or arrival, not its Nodes': several legs may meet at one Node (a driver swap, D18).
Until the arrival its destination may change: a stop is added on the way (a workshop).

The downgrade is refused while a trip beyond a draft, a confirmed Job or a realised Node or leg
exists.

Revision ID: 2c8288fbd26c
Revises: e6c13b8a5f27
Create Date: 2026-12-25 21:33:52.933457
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2c8288fbd26c"
down_revision: str | None = "e6c13b8a5f27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (name, table, event, row or statement, function body)
_TRIGGERS = (
    (
        "trip_code_counters_grow_only",
        "trip_code_counters",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'the trip code series % is not deleted', OLD.series
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.next_number < OLD.next_number THEN
                RAISE EXCEPTION 'the trip code series % only grows: % -> %',
                    OLD.series, OLD.next_number, NEW.next_number
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "trips_delete_guard",
        "trips",
        "BEFORE DELETE",
        "ROW",
        """
        BEGIN
            IF OLD.status <> 'draft' THEN
                RAISE EXCEPTION 'trip % in state % is not deleted: only a draft is',
                    OLD.id, OLD.status USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN OLD;
        END;
        """,
    ),
    (
        "trips_no_truncate",
        "trips",
        "BEFORE TRUNCATE",
        "STATEMENT",
        """
        BEGIN
            RAISE EXCEPTION 'trips is not truncated: realised trips are never removed'
                USING ERRCODE = 'restrict_violation';
        END;
        """,
    ),
    (
        "trips_immutable",
        "trips",
        "BEFORE UPDATE",
        "ROW",
        """
        BEGIN
            IF OLD.trip_code IS NOT NULL AND (NEW.trip_code IS DISTINCT FROM OLD.trip_code
                OR NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
            THEN
                RAISE EXCEPTION 'trip % keeps its code % and first confirmation',
                    OLD.id, OLD.trip_code USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "nodes_delete_guard",
        "nodes",
        "BEFORE DELETE",
        "ROW",
        """
        BEGIN
            IF OLD.actual_arrival_at IS NOT NULL OR OLD.actual_departure_at IS NOT NULL THEN
                RAISE EXCEPTION 'node % is realised and is not deleted', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN OLD;
        END;
        """,
    ),
    (
        "nodes_realised_guard",
        "nodes",
        "BEFORE UPDATE",
        "ROW",
        """
        BEGIN
            IF (NEW.node_type <> OLD.node_type
                    OR (OLD.location_id IS NOT NULL
                        AND NEW.location_id IS DISTINCT FROM OLD.location_id))
                AND (OLD.actual_arrival_at IS NOT NULL OR OLD.actual_departure_at IS NOT NULL
                    OR EXISTS (
                        SELECT 1 FROM legs
                        WHERE (to_node_id = OLD.id
                                AND (arrived_at IS NOT NULL OR actual_km IS NOT NULL))
                            OR (from_node_id = OLD.id
                                AND (departed_at IS NOT NULL OR arrived_at IS NOT NULL
                                    OR actual_km IS NOT NULL))))
            THEN
                RAISE EXCEPTION 'node % is realised: its type and place stay', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        """,
    ),
    (
        "legs_realised_guard",
        "legs",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        BEGIN
            IF (OLD.departed_at IS NOT NULL OR OLD.arrived_at IS NOT NULL
                    OR OLD.actual_km IS NOT NULL)
                AND (TG_OP = 'DELETE' OR NEW.from_node_id <> OLD.from_node_id
                    OR NEW.mode <> OLD.mode
                    OR (NEW.to_node_id <> OLD.to_node_id
                        AND (OLD.arrived_at IS NOT NULL OR OLD.actual_km IS NOT NULL))
                    OR (OLD.job_id IS NOT NULL AND NEW.job_id IS DISTINCT FROM OLD.job_id))
            THEN
                RAISE EXCEPTION 'leg % is realised: it keeps its route and its Job', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        """,
    ),
    (
        "leg_trips_realised_guard",
        "leg_trips",
        "BEFORE UPDATE OR DELETE",
        "ROW",
        """
        BEGIN
            IF (TG_OP = 'DELETE' OR NEW.leg_id <> OLD.leg_id OR NEW.trip_id <> OLD.trip_id
                    OR NEW.load_unit_attached <> OLD.load_unit_attached)
                AND EXISTS (
                    SELECT 1 FROM legs WHERE id = OLD.leg_id
                        AND (departed_at IS NOT NULL OR arrived_at IS NOT NULL
                            OR actual_km IS NOT NULL))
            THEN
                RAISE EXCEPTION 'leg % is realised and stays on trip %', OLD.leg_id, OLD.trip_id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        """,
    ),
    *(
        (
            f"{table}_no_truncate",
            table,
            "BEFORE TRUNCATE",
            "STATEMENT",
            f"""
            BEGIN
                RAISE EXCEPTION '{table} is not truncated: realised rows are never removed'
                    USING ERRCODE = 'restrict_violation';
            END;
            """,
        )
        for table in ("nodes", "legs", "leg_trips")
    ),
)


def _create_triggers() -> None:
    for name, table, event, scope, body in _TRIGGERS:
        op.execute(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $fn$ {body} $fn$")
        op.execute(
            f"CREATE TRIGGER trg_{name} {event} ON {table}"
            f" FOR EACH {scope} EXECUTE FUNCTION {name}()"
        )


def _drop_triggers() -> None:
    for name, table, _event, _scope, _body in reversed(_TRIGGERS):
        op.execute(f"DROP TRIGGER trg_{name} ON {table}")
        op.execute(f"DROP FUNCTION {name}()")


def _refuse_downgrade_with_data() -> None:
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM trips WHERE status <> 'draft') THEN
                RAISE EXCEPTION 'downgrade refused: trips beyond a draft exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM jobs WHERE price_locked_at IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: confirmed jobs exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM nodes WHERE actual_arrival_at IS NOT NULL
                OR actual_departure_at IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: realised nodes exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM legs WHERE departed_at IS NOT NULL
                OR arrived_at IS NOT NULL OR actual_km IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: realised legs exist'
                    USING ERRCODE = 'restrict_violation';
            END IF;
        END
        $guard$
        """
    )


def upgrade() -> None:
    op.create_table(
        "trip_code_counters",
        sa.Column("series", sa.String(length=10), nullable=False),
        sa.Column("next_number", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("series ~ '^[A-Z]{2,10}$'", name="ck_trip_code_counters_series"),
        sa.CheckConstraint("next_number >= 1", name="ck_trip_code_counters_next_number"),
        sa.PrimaryKeyConstraint("series"),
    )
    op.create_table(
        "nodes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("node_type", sa.String(length=20), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column(
            "activities",
            postgresql.ARRAY(sa.String(length=20)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("handling_mode", sa.String(length=10), nullable=True),
        sa.Column("planned_arrival_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("planned_departure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estimated_arrival_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estimated_departure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_arrival_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_departure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("planned_handling_minutes", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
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
            "activities <@ ARRAY['couple', 'decouple', 'plug_in', 'seal', 'tractor_change']::varchar[]",
            name="ck_nodes_activities",
        ),
        sa.CheckConstraint("handling_mode IN ('drop', 'live')", name="ck_nodes_handling_mode"),
        sa.CheckConstraint(
            "node_type IN ('border_crossing', 'customs', 'inspection', 'load_unit_dropoff', 'load_unit_pickup', 'loading', 'parking', 'port_arrival', 'port_departure', 'rail_arrival', 'rail_departure', 'terminal', 'tractor_start', 'unloading', 'wash', 'workshop')",
            name="ck_nodes_node_type",
        ),
        sa.CheckConstraint(
            "actual_arrival_at IS NULL OR actual_departure_at IS NULL OR actual_arrival_at <= actual_departure_at",
            name="ck_nodes_actual_times",
        ),
        sa.CheckConstraint(
            "estimated_arrival_at IS NULL OR estimated_departure_at IS NULL OR estimated_arrival_at <= estimated_departure_at",
            name="ck_nodes_estimated_times",
        ),
        sa.CheckConstraint(
            "planned_arrival_at IS NULL OR planned_departure_at IS NULL OR planned_arrival_at <= planned_departure_at",
            name="ck_nodes_planned_times",
        ),
        sa.CheckConstraint(
            "planned_handling_minutes IS NULL OR planned_handling_minutes >= 0",
            name="ck_nodes_planned_handling_minutes",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"], ["locations.id"], name="fk_nodes_location_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_nodes_location_id", "nodes", ["location_id"], unique=False)
    op.create_index("ix_nodes_planned_arrival_at", "nodes", ["planned_arrival_at"], unique=False)
    op.create_table(
        "jobs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("status", sa.String(length=15), server_default="open", nullable=False),
        sa.Column("truck_id", sa.UUID(), nullable=True),
        sa.Column("carrier_id", sa.UUID(), nullable=True),
        sa.Column("agreed_price_cents", sa.BigInteger(), nullable=True),
        sa.Column("price_locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_marker", sa.String(length=10), nullable=True),
        sa.Column("locked_truck_registration", sa.String(length=30), nullable=True),
        sa.Column("locked_km_price_e4", sa.BigInteger(), nullable=True),
        sa.Column("locked_minimum_charge_cents", sa.BigInteger(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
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
            "(locked_km_price_e4 IS NULL) = (locked_minimum_charge_cents IS NULL) AND (locked_km_price_e4 IS NULL OR (locked_km_price_e4 >= 0 AND locked_minimum_charge_cents >= 0 AND locked_marker IS NOT NULL AND locked_marker = 'contract'))",
            name="ck_jobs_locked_rate",
        ),
        sa.CheckConstraint(
            "(price_locked_at IS NULL) = (locked_marker IS NULL) AND (locked_marker IS NULL OR (locked_marker = 'spot') = (agreed_price_cents IS NOT NULL)) AND (locked_truck_registration IS NULL OR price_locked_at IS NOT NULL)",
            name="ck_jobs_price_lock",
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR (status = 'cancelled' AND btrim(cancel_reason) <> '')",
            name="ck_jobs_cancel_reason",
        ),
        sa.CheckConstraint(
            "locked_marker IN ('contract', 'own', 'spot')", name="ck_jobs_locked_marker"
        ),
        sa.CheckConstraint(
            "status IN ('assigned', 'cancelled', 'confirmed', 'done', 'in_progress', 'open')",
            name="ck_jobs_status",
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'done', 'in_progress', 'cancelled') OR price_locked_at IS NULL",
            name="ck_jobs_price_not_locked_early",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'cancelled') OR carrier_id IS NOT NULL",
            name="ck_jobs_carrier_assigned",
        ),
        sa.CheckConstraint(
            "status NOT IN ('confirmed', 'done', 'in_progress') OR price_locked_at IS NOT NULL",
            name="ck_jobs_price_locked_state",
        ),
        sa.CheckConstraint(
            "agreed_price_cents IS NULL OR agreed_price_cents >= 0", name="ck_jobs_agreed_price"
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"], ["carriers.id"], name="fk_jobs_carrier_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_jobs_created_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["truck_id"], ["trucks.id"], name="fk_jobs_truck_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name="fk_jobs_updated_by", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_jobs_carrier_id", "jobs", ["carrier_id"], unique=False)
    op.create_index("ix_jobs_status", "jobs", ["status"], unique=False)
    op.create_index("ix_jobs_truck_id", "jobs", ["truck_id"], unique=False)
    op.create_table(
        "job_drivers",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=False),
        sa.Column("driver_id", sa.UUID(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("change_node_id", sa.UUID(), nullable=True),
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
        postgresql.ExcludeConstraint(
            (sa.column("job_id"), "="),
            (sa.text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            using="gist",
            name="ex_job_drivers_no_overlap",
        ),
        sa.CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR starts_at < ends_at",
            name="ck_job_drivers_period",
        ),
        sa.ForeignKeyConstraint(
            ["change_node_id"],
            ["nodes.id"],
            name="fk_job_drivers_change_node_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["driver_id"], ["drivers.id"], name="fk_job_drivers_driver_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_job_drivers_job_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_job_drivers_change_node_id", "job_drivers", ["change_node_id"], unique=False
    )
    op.create_index("ix_job_drivers_driver_id", "job_drivers", ["driver_id"], unique=False)
    op.create_index("ix_job_drivers_job_id", "job_drivers", ["job_id"], unique=False)
    op.create_table(
        "legs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("from_node_id", sa.UUID(), nullable=False),
        sa.Column("to_node_id", sa.UUID(), nullable=False),
        sa.Column("mode", sa.String(length=10), server_default="road", nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("job_sequence", sa.Integer(), nullable=True),
        sa.Column("purpose", sa.String(length=20), nullable=True),
        sa.Column("drive_type_override", sa.String(length=20), nullable=True),
        sa.Column("drive_type_override_reason", sa.Text(), nullable=True),
        sa.Column("planned_km", sa.Numeric(precision=7, scale=1), nullable=True),
        sa.Column("planned_km_source", sa.String(length=10), nullable=True),
        sa.Column("actual_km", sa.Numeric(precision=7, scale=1), nullable=True),
        sa.Column("departed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("driving_minutes", sa.Integer(), nullable=True),
        sa.Column("dolly_id", sa.UUID(), nullable=True),
        sa.Column("via_location_id", sa.UUID(), nullable=True),
        sa.Column("via_location_type", sa.String(length=20), nullable=True),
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
            "(drive_type_override IS NULL) = (drive_type_override_reason IS NULL) AND (drive_type_override IS NULL OR (mode = 'road' AND drive_type_override <> 'solo' AND btrim(drive_type_override_reason) <> ''))",
            name="ck_legs_drive_type_override_reason",
        ),
        sa.CheckConstraint(
            "(via_location_id IS NULL) = (via_location_type IS NULL) AND (via_location_id IS NULL OR (mode = 'road' AND via_location_type = 'border_crossing'))",
            name="ck_legs_via_location",
        ),
        sa.CheckConstraint(
            "drive_type_override IN ('empty_trailer', 'loaded_trailer', 'loaded_truck', 'solo')",
            name="ck_legs_drive_type_override",
        ),
        sa.CheckConstraint(
            "driving_minutes IS NULL OR (driving_minutes >= 0 AND (mode = 'road' OR driving_minutes = 0))",
            name="ck_legs_driving_minutes",
        ),
        sa.CheckConstraint("mode <> 'rail' OR job_id IS NULL", name="ck_legs_rail_without_job"),
        sa.CheckConstraint("mode IN ('ferry', 'rail', 'road')", name="ck_legs_mode"),
        sa.CheckConstraint(
            "planned_km_source IN ('manual', 'routing')", name="ck_legs_planned_km_source"
        ),
        sa.CheckConstraint("purpose IN ('return_to_base')", name="ck_legs_purpose"),
        sa.CheckConstraint(
            "(job_id IS NULL) = (job_sequence IS NULL) AND (job_sequence IS NULL OR job_sequence >= 1)",
            name="ck_legs_job_sequence",
        ),
        sa.CheckConstraint(
            "(planned_km IS NULL) = (planned_km_source IS NULL) AND (planned_km IS NULL OR planned_km >= 0) AND (actual_km IS NULL OR actual_km >= 0)",
            name="ck_legs_km",
        ),
        sa.CheckConstraint(
            "departed_at IS NULL OR arrived_at IS NULL OR departed_at <= arrived_at",
            name="ck_legs_actual_times",
        ),
        sa.CheckConstraint("from_node_id <> to_node_id", name="ck_legs_two_nodes"),
        sa.ForeignKeyConstraint(
            ["dolly_id"], ["dollies.id"], name="fk_legs_dolly_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["from_node_id"], ["nodes.id"], name="fk_legs_from_node_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_legs_job_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["to_node_id"], ["nodes.id"], name="fk_legs_to_node_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["via_location_id", "via_location_type"],
            ["locations.id", "locations.type"],
            name="fk_legs_via_location_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "job_id",
            "job_sequence",
            deferrable=True,
            initially="DEFERRED",
            name="uq_legs_job_id_job_sequence",
        ),
    )
    op.create_index("ix_legs_dolly_id", "legs", ["dolly_id"], unique=False)
    op.create_index("ix_legs_from_node_id", "legs", ["from_node_id"], unique=False)
    op.create_index("ix_legs_to_node_id", "legs", ["to_node_id"], unique=False)
    op.create_index("ix_legs_via_location_id", "legs", ["via_location_id"], unique=False)
    op.create_table(
        "round_trips",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("load_unit_id", sa.UUID(), nullable=False),
        sa.Column("home_terminal_id", sa.UUID(), nullable=False),
        sa.Column(
            "home_terminal_type",
            sa.String(length=20),
            server_default=sa.text("'terminal'"),
            nullable=False,
        ),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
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
        sa.CheckConstraint("home_terminal_type = 'terminal'", name="ck_round_trips_home_terminal"),
        sa.CheckConstraint(
            "status <> 'closed' OR ended_on IS NOT NULL", name="ck_round_trips_closed_end"
        ),
        sa.CheckConstraint("status IN ('closed', 'open')", name="ck_round_trips_status"),
        sa.CheckConstraint(
            "ended_on IS NULL OR started_on <= ended_on", name="ck_round_trips_period"
        ),
        sa.ForeignKeyConstraint(
            ["home_terminal_id", "home_terminal_type"],
            ["locations.id", "locations.type"],
            name="fk_round_trips_home_terminal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["load_unit_id"],
            ["load_units.id"],
            name="fk_round_trips_load_unit_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "load_unit_id", name="uq_round_trips_id_load_unit_id"),
    )
    op.create_index(
        "ix_round_trips_home_terminal_id", "round_trips", ["home_terminal_id"], unique=False
    )
    op.create_index("ix_round_trips_load_unit_id", "round_trips", ["load_unit_id"], unique=False)
    op.create_table(
        "trips",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("trip_code", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("load_unit_id", sa.UUID(), nullable=True),
        sa.Column("round_trip_id", sa.UUID(), nullable=True),
        sa.Column("round_trip_role", sa.String(length=12), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.UUID(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("financially_closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("financially_closed_by", sa.UUID(), nullable=True),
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
            "(status NOT IN ('closed', 'confirmed', 'in_progress', 'loads_delivered') OR trip_code IS NOT NULL) AND (status NOT IN ('draft', 'planned') OR trip_code IS NULL)",
            name="ck_trips_trip_code_state",
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR (status = 'cancelled' AND btrim(cancel_reason) <> '')",
            name="ck_trips_cancel_reason",
        ),
        sa.CheckConstraint(
            "round_trip_role IN ('outbound', 'positioning', 'return')",
            name="ck_trips_round_trip_role",
        ),
        sa.CheckConstraint(
            "status IN ('cancelled', 'closed', 'confirmed', 'draft', 'in_progress', 'loads_delivered', 'planned')",
            name="ck_trips_status",
        ),
        sa.CheckConstraint(
            "trip_code IS NULL OR trip_code ~ '^TR-[0-9]{6,}$'", name="ck_trips_trip_code_format"
        ),
        sa.CheckConstraint(
            "(confirmed_at IS NULL) = (trip_code IS NULL)", name="ck_trips_confirmed_at"
        ),
        sa.CheckConstraint(
            "(financially_closed_at IS NULL) = (financially_closed_by IS NULL)",
            name="ck_trips_financially_closed",
        ),
        sa.CheckConstraint(
            "round_trip_id IS NULL OR load_unit_id IS NOT NULL", name="ck_trips_round_trip_unit"
        ),
        sa.CheckConstraint(
            "round_trip_role IS NULL OR round_trip_id IS NOT NULL",
            name="ck_trips_round_trip_role_given",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"], ["users.id"], name="fk_trips_confirmed_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_trips_created_by", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["financially_closed_by"],
            ["users.id"],
            name="fk_trips_financially_closed_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["load_unit_id"], ["load_units.id"], name="fk_trips_load_unit_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["round_trip_id", "load_unit_id"],
            ["round_trips.id", "round_trips.load_unit_id"],
            name="fk_trips_round_trip_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name="fk_trips_updated_by", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trip_code", name="uq_trips_trip_code"),
    )
    op.create_index("ix_trips_load_unit_id", "trips", ["load_unit_id"], unique=False)
    op.create_index("ix_trips_round_trip_id", "trips", ["round_trip_id"], unique=False)
    op.create_index("ix_trips_status", "trips", ["status"], unique=False)
    op.create_table(
        "leg_trips",
        sa.Column("leg_id", sa.UUID(), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "load_unit_attached", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("sequence >= 1", name="ck_leg_trips_sequence"),
        sa.ForeignKeyConstraint(
            ["leg_id"], ["legs.id"], name="fk_leg_trips_leg_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name="fk_leg_trips_trip_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("leg_id", "trip_id"),
        sa.UniqueConstraint(
            "trip_id",
            "sequence",
            deferrable=True,
            initially="DEFERRED",
            name="uq_leg_trips_trip_id_sequence",
        ),
    )
    op.create_table(
        "order_nodes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("node_id", sa.UUID(), nullable=False),
        sa.Column("trip_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("handling_minutes", sa.Integer(), nullable=True),
        sa.Column("loading_position", sa.String(length=50), nullable=True),
        sa.Column("compartment_number", sa.SmallInteger(), nullable=True),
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
        sa.CheckConstraint("action IN ('load', 'remain', 'unload')", name="ck_order_nodes_action"),
        sa.CheckConstraint(
            "loading_position IS NULL OR btrim(loading_position) <> ''",
            name="ck_order_nodes_loading_position_not_blank",
        ),
        sa.CheckConstraint(
            "compartment_number IS NULL OR compartment_number >= 1",
            name="ck_order_nodes_compartment_number",
        ),
        sa.CheckConstraint(
            "handling_minutes IS NULL OR handling_minutes >= 0",
            name="ck_order_nodes_handling_minutes",
        ),
        sa.CheckConstraint("sequence >= 1", name="ck_order_nodes_sequence"),
        sa.ForeignKeyConstraint(
            ["node_id"], ["nodes.id"], name="fk_order_nodes_node_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_order_nodes_order_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name="fk_order_nodes_trip_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "node_id",
            "sequence",
            deferrable=True,
            initially="DEFERRED",
            name="uq_order_nodes_node_id_sequence",
        ),
        sa.UniqueConstraint(
            "node_id", "trip_id", "order_id", "action", name="uq_order_nodes_node_trip_order"
        ),
    )
    op.create_index("ix_order_nodes_order_id", "order_nodes", ["order_id"], unique=False)
    op.create_index("ix_order_nodes_trip_id", "order_nodes", ["trip_id"], unique=False)

    _create_triggers()


def downgrade() -> None:
    _refuse_downgrade_with_data()
    _drop_triggers()
    op.drop_index("ix_order_nodes_trip_id", table_name="order_nodes")
    op.drop_index("ix_order_nodes_order_id", table_name="order_nodes")
    op.drop_table("order_nodes")
    op.drop_table("leg_trips")
    op.drop_index("ix_trips_status", table_name="trips")
    op.drop_index("ix_trips_round_trip_id", table_name="trips")
    op.drop_index("ix_trips_load_unit_id", table_name="trips")
    op.drop_table("trips")
    op.drop_index("ix_round_trips_load_unit_id", table_name="round_trips")
    op.drop_index("ix_round_trips_home_terminal_id", table_name="round_trips")
    op.drop_table("round_trips")
    op.drop_index("ix_legs_via_location_id", table_name="legs")
    op.drop_index("ix_legs_to_node_id", table_name="legs")
    op.drop_index("ix_legs_from_node_id", table_name="legs")
    op.drop_index("ix_legs_dolly_id", table_name="legs")
    op.drop_table("legs")
    op.drop_index("ix_job_drivers_job_id", table_name="job_drivers")
    op.drop_index("ix_job_drivers_driver_id", table_name="job_drivers")
    op.drop_index("ix_job_drivers_change_node_id", table_name="job_drivers")
    op.drop_table("job_drivers")
    op.drop_index("ix_jobs_truck_id", table_name="jobs")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_index("ix_jobs_carrier_id", table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("ix_nodes_planned_arrival_at", table_name="nodes")
    op.drop_index("ix_nodes_location_id", table_name="nodes")
    op.drop_table("nodes")
    op.drop_table("trip_code_counters")
