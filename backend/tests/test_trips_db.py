"""Constraints, triggers and the code series of the 2C-2a-1 trip tables."""

import re
import uuid
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from db.models import (
    HandlingEvent,
    Job,
    JobDriver,
    Leg,
    LegTrip,
    Node,
    NodeAppointment,
    NodeTrip,
    NodeTripTemperature,
    OrderNode,
    RoundTrip,
    Trip,
    TripCodeCounter,
    TripResponsibility,
    in_list,
)
from db.trip_codes import allocate_trip_code
from domain.appointments import AppointmentChannel, AppointmentStatus
from domain.carrier_rates import CarrierMarker
from domain.handling import HandlingEventType, HandlingSource
from domain.job_states import JobStatus
from domain.km_types import DriveType
from domain.orders import PalletType
from domain.responsibility import ResponsibilityEnd
from domain.trip_states import CODE_STATES, NO_CODE_STATES, TripStatus
from domain.trip_vocabulary import (
    HandlingMode,
    KmSource,
    LegPurpose,
    NodeActivity,
    NodeType,
    NoticeChannel,
    OrderAction,
    RoundTripRole,
    RoundTripStatus,
    TravelMode,
)
from tests.test_domain_orders import _checks
from tests.test_fleet_db import _body, _trailer, _truck
from tests.test_orders_db import _order, _refused, _violates
from tests.test_registers_db import _carrier, _customer, _driver, _insert, _location

pytestmark = pytest.mark.usefixtures("clean_registers")

MIGRATION = (
    Path(__file__).parents[1] / "migrations/versions/2c8288fbd26c_trips_nodes_legs_and_jobs.py"
)
EVENTS_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/a40171232e09_events_responsibilities_and_appointments.py"
)
TRAILER_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/2398f959a9e6_node_instructions_per_trailer_and_moved_.py"
)
MODELS = (TripCodeCounter, RoundTrip, Trip, Job, JobDriver, Node, Leg, LegTrip, OrderNode)
EVENT_MODELS = (HandlingEvent, TripResponsibility, NodeAppointment, NodeTrip, NodeTripTemperature)
NOW = datetime(2026, 12, 14, 8, tzinfo=UTC)


# --- the models, the migration and the domain say the same


@pytest.mark.parametrize(
    ("model", "name", "column", "enum"),
    [
        (RoundTrip, "ck_round_trips_status", "status", RoundTripStatus),
        (Trip, "ck_trips_status", "status", TripStatus),
        (Trip, "ck_trips_round_trip_role", "round_trip_role", RoundTripRole),
        (Job, "ck_jobs_status", "status", JobStatus),
        (Job, "ck_jobs_locked_marker", "locked_marker", CarrierMarker),
        (Node, "ck_nodes_node_type", "node_type", NodeType),
        (Node, "ck_nodes_handling_mode", "handling_mode", HandlingMode),
        (Leg, "ck_legs_mode", "mode", TravelMode),
        (Leg, "ck_legs_purpose", "purpose", LegPurpose),
        (Leg, "ck_legs_drive_type_override", "drive_type_override", DriveType),
        (Leg, "ck_legs_planned_km_source", "planned_km_source", KmSource),
        (OrderNode, "ck_order_nodes_action", "action", OrderAction),
        (Node, "ck_nodes_notice_channel", "notice_channel", NoticeChannel),
        (HandlingEvent, "ck_handling_events_event_type", "event_type", HandlingEventType),
        (HandlingEvent, "ck_handling_events_source", "source", HandlingSource),
        (HandlingEvent, "ck_handling_events_pallet_type", "pallet_type", PalletType),
        (
            TripResponsibility,
            "ck_trip_responsibilities_end_reason",
            "end_reason",
            ResponsibilityEnd,
        ),
        (NodeAppointment, "ck_node_appointments_status", "status", AppointmentStatus),
        (NodeAppointment, "ck_node_appointments_channel", "channel", AppointmentChannel),
    ],
)
def test_check_lists_match_the_domain(
    model: type, name: str, column: str, enum: type[StrEnum]
) -> None:
    assert _checks(model)[name] == in_list(column, enum)
    for value in enum:
        assert f"'{value.value}'" in _checks(model)[name]


def test_every_check_is_written_out_in_the_migration() -> None:
    texts = [
        m.read_text(encoding="utf-8") for m in (MIGRATION, EVENTS_MIGRATION, TRAILER_MIGRATION)
    ]
    migration = re.sub(r'"\s*"', "", "\n".join(texts))
    for model in MODELS + EVENT_MODELS:
        for name, sql in _checks(model).items():
            assert f'"{sql}"' in migration, name


def test_state_and_activity_lists_match_the_domain() -> None:
    activities = set(re.findall(r"'([^']+)'", _checks(Node)["ck_nodes_activities"]))
    assert activities == {a.value for a in NodeActivity}
    codes = set(re.findall(r"'([^']+)'", _checks(Trip)["ck_trips_trip_code_state"]))
    assert codes == {s.value for s in CODE_STATES | NO_CODE_STATES}
    assert set(TripStatus) == CODE_STATES | NO_CODE_STATES | {TripStatus.CANCELLED}


# --- helpers


def _node(engine: Engine, location: uuid.UUID | None = None, **kw: Any) -> uuid.UUID:
    return _insert(engine, "nodes", **{"node_type": "loading", "location_id": location, **kw})


def _leg(engine: Engine, start: uuid.UUID, end: uuid.UUID, **kw: Any) -> uuid.UUID:
    return _insert(engine, "legs", from_node_id=start, to_node_id=end, **kw)


def _join(engine: Engine, leg: uuid.UUID, trip: uuid.UUID, sequence: int, **kw: Any) -> None:
    values = {"leg_id": leg, "trip_id": trip, "sequence": sequence, **kw}
    with engine.begin() as conn:
        conn.execute(
            text(
                f"INSERT INTO leg_trips ({', '.join(values)})"
                f" VALUES ({', '.join(f':{k}' for k in values)})"
            ),
            values,
        )


CONFIRMED = {"status": "confirmed", "trip_code": "TR-000001", "confirmed_at": NOW}


# --- trips and round trips


def test_a_draft_trip_needs_nothing(test_engine: Engine) -> None:
    trip = _insert(test_engine, "trips", status="draft")
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM trips WHERE id = :i"), {"i": trip})


def test_the_code_exists_from_the_first_confirmation_d146(test_engine: Engine) -> None:
    code = "ck_trips_trip_code_state"
    _violates(code, _insert, test_engine, "trips", **{**CONFIRMED, "status": "planned"})
    _violates(code, _insert, test_engine, "trips", status="confirmed")
    _violates(
        "ck_trips_trip_code_format",
        _insert,
        test_engine,
        "trips",
        **{**CONFIRMED, "trip_code": "TR-1"},
    )
    trip = _insert(test_engine, "trips", **CONFIRMED)
    _violates("uq_trips_trip_code", _insert, test_engine, "trips", **CONFIRMED)
    _refused(
        test_engine,
        "keeps its code",
        "UPDATE trips SET trip_code = 'TR-000009' WHERE id = :i",
        i=trip,
    )
    # cancelled after the confirmation: the code stays; cancelled before it: there never was one
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE trips SET status = 'cancelled', cancel_reason = 'Demo' WHERE id = :i"),
            {"i": trip},
        )
    _insert(test_engine, "trips", status="cancelled")
    _refused(test_engine, "is not deleted", "DELETE FROM trips WHERE id = :i", i=trip)


def test_trip_tables_are_never_truncated(test_engine: Engine) -> None:
    for table in ("trips", "nodes", "legs", "leg_trips"):
        _refused(test_engine, "not truncated", f"TRUNCATE {table} CASCADE")


def test_a_trip_and_its_round_trip_share_the_load_unit(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    unit, other = _trailer(test_engine, carrier), _trailer(test_engine, carrier)
    home = _location(test_engine, "Demo Home", type="terminal", loading_docks=2, cold_storage=False)
    round_trip = _insert(
        test_engine,
        "round_trips",
        load_unit_id=unit,
        home_terminal_id=home,
        started_on=date(2026, 12, 14),
    )
    _insert(
        test_engine,
        "trips",
        load_unit_id=unit,
        round_trip_id=round_trip,
        round_trip_role="outbound",
    )
    _violates(
        "fk_trips_round_trip_id",
        _insert,
        test_engine,
        "trips",
        load_unit_id=other,
        round_trip_id=round_trip,
    )
    _violates("ck_trips_round_trip_unit", _insert, test_engine, "trips", round_trip_id=round_trip)
    _violates(
        "ck_trips_round_trip_role_given",
        _insert,
        test_engine,
        "trips",
        load_unit_id=unit,
        round_trip_role="return",
    )


# --- jobs


def test_a_confirmed_job_has_its_price_locked_d151(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    base = {"carrier_id": carrier, "status": "confirmed"}
    locked = {**base, "price_locked_at": NOW}
    _insert(test_engine, "jobs", status="open")
    _violates("ck_jobs_carrier_assigned", _insert, test_engine, "jobs", status="assigned")
    _violates("ck_jobs_price_locked_state", _insert, test_engine, "jobs", **base)
    # contract with its rate, contract without one (a warning), own and spot
    rate = {"locked_km_price_e4": 12000, "locked_minimum_charge_cents": 15000}
    _insert(test_engine, "jobs", **locked, locked_marker="contract", **rate)
    _insert(test_engine, "jobs", **locked, locked_marker="contract")
    _insert(test_engine, "jobs", **locked, locked_marker="own")
    _insert(test_engine, "jobs", **locked, locked_marker="spot", agreed_price_cents=45000)
    for marker, extra, name in (
        ("spot", {}, "ck_jobs_price_lock"),
        ("own", {"agreed_price_cents": 1}, "ck_jobs_price_lock"),
        ("own", rate, "ck_jobs_locked_rate"),
        ("contract", {"locked_km_price_e4": 1}, "ck_jobs_locked_rate"),
    ):
        _violates(name, _insert, test_engine, "jobs", **locked, locked_marker=marker, **extra)
    _violates(
        "ck_jobs_price_not_locked_early",
        _insert,
        test_engine,
        "jobs",
        **{**locked, "status": "assigned"},
        locked_marker="own",
    )


def test_the_drivers_of_a_job_do_not_overlap(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    job = _insert(test_engine, "jobs", carrier_id=carrier)
    first = _driver(test_engine, carrier)
    second = _driver(test_engine, carrier, "Demo Driver B")
    _insert(test_engine, "job_drivers", job_id=job, driver_id=first, ends_at=NOW)
    _insert(test_engine, "job_drivers", job_id=job, driver_id=second, starts_at=NOW)
    _violates(
        "ex_job_drivers_no_overlap",
        _insert,
        test_engine,
        "job_drivers",
        job_id=job,
        driver_id=first,
    )


# --- nodes, legs and what they carry


def test_node_times_and_activities(test_engine: Engine) -> None:
    _node(test_engine, activities=["couple", "plug_in"])
    _violates("ck_nodes_activities", _node, test_engine, activities=["couple", "dance"])
    _violates(
        "ck_nodes_planned_times",
        _node,
        test_engine,
        planned_arrival_at=NOW,
        planned_departure_at=NOW.replace(hour=7),
    )


def test_leg_rules(test_engine: Engine) -> None:
    a, b = _node(test_engine), _node(test_engine)
    job = _insert(test_engine, "jobs", status="open")
    _violates("ck_legs_two_nodes", _leg, test_engine, a, a)
    _violates(
        "ck_legs_rail_without_job", _leg, test_engine, a, b, mode="rail", job_id=job, job_sequence=1
    )
    _violates("ck_legs_job_sequence", _leg, test_engine, a, b, job_id=job)
    _violates("ck_legs_km", _leg, test_engine, a, b, planned_km="100.0")
    _violates("ck_legs_driving_minutes", _leg, test_engine, a, b, mode="ferry", driving_minutes=5)
    override = "ck_legs_drive_type_override_reason"
    _violates(override, _leg, test_engine, a, b, drive_type_override="loaded_trailer")
    _violates(
        override,
        _leg,
        test_engine,
        a,
        b,
        drive_type_override="solo",
        drive_type_override_reason="Demo",
    )
    port = _location(test_engine, "Demo Port", type="port")
    _violates(
        "ck_legs_via_location",
        _leg,
        test_engine,
        a,
        b,
        via_location_id=port,
        via_location_type="port",
    )
    _leg(test_engine, a, b, planned_km="100.5", planned_km_source="manual", driving_minutes=80)


def test_legs_are_reordered_in_one_transaction(test_engine: Engine) -> None:
    nodes = [_node(test_engine) for _ in range(3)]
    trip = _insert(test_engine, "trips", status="draft")
    legs = [_leg(test_engine, nodes[0], nodes[1]), _leg(test_engine, nodes[1], nodes[2])]
    for sequence, leg in enumerate(legs, start=1):
        _join(test_engine, leg, trip, sequence)
    with test_engine.begin() as conn:
        for leg, sequence in ((legs[0], 2), (legs[1], 1)):
            conn.execute(
                text("UPDATE leg_trips SET sequence = :s WHERE leg_id = :l"),
                {"s": sequence, "l": leg},
            )
    with pytest.raises(IntegrityError), test_engine.begin() as conn:
        conn.execute(text("UPDATE leg_trips SET sequence = 1"))


def test_a_combination_shares_the_leg_and_a_cross_dock_the_node(test_engine: Engine) -> None:
    """A rigid truck with a trailer: one leg on two trips (D55). At the terminal the order moves
    from the truck's body to the trailer within one Node (D14, D71)."""
    carrier = _carrier(test_engine)
    truck = _truck(test_engine, carrier, type="rigid_truck", drawbar_hitch=True)
    body = _body(test_engine, carrier, truck)
    trailer = _trailer(test_engine, carrier)
    place = _location(test_engine)
    order = _order(test_engine, _customer(test_engine), place, base="open")
    body_trip = _insert(test_engine, "trips", load_unit_id=body)
    trailer_trip = _insert(test_engine, "trips", load_unit_id=trailer)
    nodes = [_node(test_engine, place) for _ in range(2)]
    leg = _leg(test_engine, *nodes, planned_km="50", planned_km_source="manual")
    _join(test_engine, leg, body_trip, 1)
    _join(test_engine, leg, trailer_trip, 1)

    def handle(trip: uuid.UUID, action: str, sequence: int) -> None:
        _insert(
            test_engine,
            "order_nodes",
            order_id=order,
            node_id=nodes[1],
            trip_id=trip,
            action=action,
            sequence=sequence,
        )

    handle(body_trip, "unload", 1)
    handle(trailer_trip, "load", 2)
    _violates("uq_order_nodes_node_trip_order", handle, trailer_trip, "load", 3)
    _violates("uq_order_nodes_node_id_sequence", handle, trailer_trip, "remain", 2)


def test_a_driven_leg_stays_rule_9(test_engine: Engine) -> None:
    a, b, c = (_node(test_engine) for _ in range(3))
    trip = _insert(test_engine, "trips", status="draft")
    jobs = [_insert(test_engine, "jobs", status="open") for _ in range(2)]
    done = _leg(test_engine, a, b, job_id=jobs[0], job_sequence=1)
    # driver 2 waits at the same Node: this leg is not driven yet (D18)
    ahead = _leg(test_engine, b, c, job_id=jobs[1], job_sequence=1)
    _join(test_engine, done, trip, 1)
    _join(test_engine, ahead, trip, 2)
    with test_engine.begin() as conn:
        # only the arrival was reported, and tractor 1 has already left the Node
        conn.execute(text("UPDATE legs SET arrived_at = now() WHERE id = :i"), {"i": done})
        conn.execute(text("UPDATE nodes SET actual_departure_at = now() WHERE id = :i"), {"i": b})
    stays = "is realised"
    _refused(test_engine, stays, "DELETE FROM leg_trips WHERE leg_id = :i", i=done)
    _refused(test_engine, stays, "DELETE FROM legs WHERE id = :i", i=done)
    for change in (
        "to_node_id = :c",
        "from_node_id = :c",
        "mode = 'ferry'",
        "job_id = :j",
        "job_id = NULL, job_sequence = NULL",
    ):
        params = {k: v for k, v in {"c": c, "j": jobs[1]}.items() if f":{k}" in change}
        _refused(test_engine, stays, f"UPDATE legs SET {change} WHERE id = :i", i=done, **params)
    _refused(
        test_engine,
        stays,
        "UPDATE leg_trips SET load_unit_attached = false WHERE leg_id = :i",
        i=done,
    )
    with test_engine.begin() as conn:
        # its km may still come in, and the leg ahead may be replanned
        conn.execute(text("UPDATE legs SET actual_km = 81.2 WHERE id = :i"), {"i": done})
        conn.execute(text("DELETE FROM leg_trips WHERE leg_id = :i"), {"i": ahead})
        conn.execute(text("DELETE FROM legs WHERE id = :i"), {"i": ahead})
    _violates(
        "ck_legs_actual_times",
        _leg,
        test_engine,
        b,
        c,
        departed_at=NOW,
        arrived_at=NOW.replace(hour=7),
    )


def test_a_stop_is_added_to_a_leg_under_way(test_engine: Engine) -> None:
    a, workshop, b = (_node(test_engine) for _ in range(3))
    leg = _leg(test_engine, a, b, departed_at=NOW)
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE legs SET to_node_id = :w WHERE id = :i"), {"w": workshop, "i": leg}
        )
    _leg(test_engine, workshop, b)
    _refused(
        test_engine, "is realised", "UPDATE legs SET from_node_id = :b WHERE id = :i", i=leg, b=b
    )


def test_a_leg_driven_without_a_job_gets_it_afterwards(test_engine: Engine) -> None:
    leg = _leg(test_engine, _node(test_engine), _node(test_engine), departed_at=NOW)
    job = _insert(test_engine, "jobs", status="open")
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE legs SET job_id = :j, job_sequence = 1 WHERE id = :i"),
            {"j": job, "i": leg},
        )


def test_a_visited_node_keeps_its_place_and_type(test_engine: Engine) -> None:
    here, there = _location(test_engine, "Demo Here"), _location(test_engine, "Demo There")
    node = _node(test_engine, here, actual_arrival_at=NOW)
    stays = "is realised"
    _refused(test_engine, stays, "DELETE FROM nodes WHERE id = :i", i=node)
    _refused(test_engine, stays, "UPDATE nodes SET location_id = :l WHERE id = :i", i=node, l=there)
    _refused(test_engine, stays, "UPDATE nodes SET node_type = 'unloading' WHERE id = :i", i=node)
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE nodes SET actual_departure_at = now() WHERE id = :i"), {"i": node}
        )


def test_the_ends_of_a_driven_leg_keep_their_place(test_engine: Engine) -> None:
    """The leg alone tells that it is driven: the Nodes have no actual times of their own."""
    here, there = _location(test_engine, "Demo Here"), _location(test_engine, "Demo There")
    start, end = _node(test_engine, here), _node(test_engine, here)
    leg = _leg(test_engine, start, end, departed_at=NOW)
    move = "UPDATE nodes SET location_id = :l WHERE id = :i"
    _refused(test_engine, "is realised", move, i=start, l=there)
    with test_engine.begin() as conn:  # under way: the destination may still change
        conn.execute(text(move), {"i": end, "l": there})
        conn.execute(text("UPDATE legs SET arrived_at = :t WHERE id = :i"), {"t": NOW, "i": leg})
    _refused(test_engine, "is realised", move, i=end, l=here)


# --- the code series


def test_trip_codes_run_without_gaps(test_engine: Engine) -> None:
    sessions = sessionmaker(bind=test_engine)

    def take(session: Session) -> str:
        return allocate_trip_code(session)

    with sessions() as session, session.begin():
        assert take(session) == "TR-000001"
    with sessions() as session:
        assert take(session) == "TR-000002"
        session.rollback()  # the confirmation failed
    with sessions() as session, session.begin():
        assert take(session) == "TR-000002"
    _refused(test_engine, "only grows", "UPDATE trip_code_counters SET next_number = 1")
    _refused(test_engine, "is not deleted", "DELETE FROM trip_code_counters")
