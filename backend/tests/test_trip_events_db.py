"""Events, responsibilities, bookings, holds and emptied actual values (2C-2a-2)."""

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from db.models import User
from db.orders import effective_holds, trips_of_orders
from domain.holds import HoldOrigin
from tests.test_holds_db import _hold
from tests.test_orders_db import _order, _refused, _violates
from tests.test_registers_db import _customer, _insert, _location
from tests.test_trips_db import _leg, _node

pytestmark = pytest.mark.usefixtures("clean_registers")

NOW = datetime(2026, 12, 14, 8, tzinfo=UTC)


@pytest.fixture
def user(add_user: Callable[..., User]) -> uuid.UUID:
    return add_user(email=f"events-{uuid.uuid4()}@demo.example.com").id


@pytest.fixture
def stop(test_engine: Engine, user: uuid.UUID) -> dict[str, Any]:
    """An order loaded and another unloaded at one Node of a trip; the values of an event."""
    place = _location(test_engine)
    order = _order(test_engine, _customer(test_engine), place, base="open")
    trip, node = _insert(test_engine, "trips", status="draft"), _node(test_engine, place)
    values = {"order_id": order, "node_id": node, "trip_id": trip}
    _insert(test_engine, "order_nodes", **values, action="load", sequence=1)
    return {**values, "occurred_at": NOW, "created_by": user}


def _event(engine: Engine, stop: dict[str, Any], event_type: str = "load", **kw: Any) -> uuid.UUID:
    return _insert(engine, "handling_events", **{**stop, "event_type": event_type, **kw})


def _run(engine: Engine, sql: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql), params)


# --- handling events


def test_an_event_needs_its_planned_handling(test_engine: Engine, stop: dict[str, Any]) -> None:
    for event_type in ("iop", "load", "precool_confirmed"):
        _event(test_engine, stop, event_type)
    for event_type in ("unload", "iod", "pod"):  # the order is only loaded here
        with pytest.raises(Exception, match="has no planned handling"):
            _event(test_engine, stop, event_type)
    with pytest.raises(Exception, match="has no planned handling"):
        _event(test_engine, {**stop, "node_id": _node(test_engine)})


def test_events_are_append_only(test_engine: Engine, stop: dict[str, Any]) -> None:
    event = _event(test_engine, stop)
    reversed_only = "is reversed, not changed or deleted"
    _refused(test_engine, reversed_only, "DELETE FROM handling_events WHERE id = :i", i=event)
    _refused(
        test_engine, reversed_only, "UPDATE handling_events SET quantity = 1 WHERE id = :i", i=event
    )
    for table in ("handling_events", "trip_responsibilities", "node_appointments"):
        _refused(test_engine, "not truncated", f"TRUNCATE {table} CASCADE")


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("ck_handling_events_event_type", {"event_type": "lost"}),
        ("ck_handling_events_quantity", {"quantity": 0}),
        ("ck_handling_events_counts_when_moved", {"event_type": "iop", "quantity": 3}),
        ("ck_handling_events_pallets", {"pallets_exchanged": 3}),
        ("ck_handling_events_pallets", {"pallet_type": "EUR", "pallets_not_exchanged": -1}),
        ("ck_handling_events_manual_creator", {"created_by": None}),
        ("ck_handling_events_derived_from", {"source": "derived"}),
        ("ck_handling_events_note_not_blank", {"note": " "}),
    ],
)
def test_event_rejections(
    test_engine: Engine, stop: dict[str, Any], constraint: str, changes: dict[str, Any]
) -> None:
    if changes.get("event_type") == "lost":
        # an unknown type has no planned loading, so give it the unloading the guard looks for
        _run(test_engine, "UPDATE order_nodes SET action = 'unload'")
    _violates(constraint, _event, test_engine, stop, **changes)


def test_a_reversal_repeats_its_event_once(test_engine: Engine, stop: dict[str, Any]) -> None:
    event = _event(
        test_engine, stop, quantity=20, pallet_type="EUR", pallets_exchanged=18,
        pallets_not_exchanged=2,
    )  # fmt: skip
    reversal: dict[str, Any] = {"reversal_of_id": event, "note": "Demo: counted wrong"}
    _violates("ck_handling_events_reversal_reason", _event, test_engine, stop, reversal_of_id=event)
    with pytest.raises(Exception, match="a reversal repeats the event"):
        _event(test_engine, stop, "iop", **reversal)
    counter = _event(test_engine, stop, **reversal)
    _violates("uq_handling_events_reversal_of_id", _event, test_engine, stop, **reversal)
    with pytest.raises(Exception, match="a reversal repeats the event"):
        _event(test_engine, stop, reversal_of_id=counter, note="Demo")


def test_a_derived_event_names_its_sources(test_engine: Engine, stop: dict[str, Any]) -> None:
    sources = [_event(test_engine, stop, quantity=q) for q in (12, 8)]
    derived: dict[str, Any] = {"source": "derived", "created_by": None}
    _event(test_engine, stop, quantity=20, derived_from_ids=sources, **derived)
    for wrong in ([uuid.uuid4()], [_event(test_engine, stop, "iop")]):
        with pytest.raises(Exception, match="events of the same handling"):
            _event(test_engine, stop, derived_from_ids=wrong, **derived)


def test_a_realised_handling_stays_until_reversed(
    test_engine: Engine, stop: dict[str, Any]
) -> None:
    event = _event(test_engine, stop)
    other = _node(test_engine)
    stays = "is realised and stays"
    _refused(test_engine, stays, "DELETE FROM order_nodes")
    _refused(test_engine, stays, "UPDATE order_nodes SET node_id = :n", n=other)
    _refused(test_engine, stays, "UPDATE order_nodes SET action = 'remain'")
    _run(test_engine, "UPDATE order_nodes SET sequence = 2")  # the loading order may change
    place = _location(test_engine, "Demo Elsewhere")
    move = "UPDATE nodes SET location_id = :l WHERE id = :i"
    keeps = "keeps its place and type"
    _refused(test_engine, keeps, move, l=place, i=stop["node_id"])
    _refused(test_engine, keeps, "UPDATE nodes SET node_type = 'unloading'")
    _run(test_engine, "UPDATE nodes SET note = 'Demo'")
    _event(test_engine, stop, reversal_of_id=event, note="Demo: wrong order")
    _run(test_engine, move, l=place, i=stop["node_id"])
    _run(test_engine, "UPDATE order_nodes SET node_id = :n", n=other)
    _run(test_engine, "DELETE FROM order_nodes")


# --- responsibility


def _take(engine: Engine, trip: uuid.UUID, user: uuid.UUID, **kw: Any) -> uuid.UUID:
    return _insert(
        engine, "trip_responsibilities", trip_id=trip, user_id=user, started_by=user, **kw
    )


END = "ended_at = now(), ended_by = user_id, end_reason = 'handback'"


def test_one_person_at_a_time_is_responsible(test_engine: Engine, user: uuid.UUID) -> None:
    trip = _insert(test_engine, "trips", status="planned")
    period = _take(test_engine, trip, user)
    _violates("uq_trip_responsibilities_open", _take, test_engine, trip, user)
    _violates(
        "ck_trip_responsibilities_end_complete",
        _run,
        test_engine,
        "UPDATE trip_responsibilities SET ended_at = now()",
    )
    only_end = "only the end of an open period"
    _refused(test_engine, only_end, "UPDATE trip_responsibilities SET started_at = :t", t=NOW)
    _run(test_engine, f"UPDATE trip_responsibilities SET {END} WHERE id = :i", i=period)
    _refused(test_engine, only_end, f"UPDATE trip_responsibilities SET {END}")
    _refused(test_engine, "is ended, not deleted", "DELETE FROM trip_responsibilities")
    _take(test_engine, trip, user)


def test_the_periods_go_with_a_deleted_draft(test_engine: Engine, user: uuid.UUID) -> None:
    trip = _insert(test_engine, "trips", status="draft")
    _take(test_engine, trip, user)
    _run(test_engine, "DELETE FROM trips WHERE id = :i", i=trip)


# --- bookings


def _book(engine: Engine, node: uuid.UUID, user: uuid.UUID, **kw: Any) -> uuid.UUID:
    values = {"node_id": node, "channel": "portal", "created_by": user, **kw}
    return _insert(engine, "node_appointments", **values)


SLOT = {"slot_start": NOW, "slot_end": NOW.replace(hour=9)}
CANCEL = (
    "UPDATE node_appointments SET status = 'cancelled', cancelled_at = now(),"
    " cancelled_by = created_by, cancel_reason = 'Demo: moved' WHERE id = :i"
)


def test_a_booking_is_moved_by_a_new_one(test_engine: Engine, user: uuid.UUID) -> None:
    node = _node(test_engine)
    booking = _book(test_engine, node, user)
    _violates(
        "ck_node_appointments_booked",
        _run,
        test_engine,
        "UPDATE node_appointments SET status = 'booked'",
    )
    _run(
        test_engine,
        "UPDATE node_appointments SET status = 'booked', booking_ref = 'DEMO-1',"
        " slot_start = :a, slot_end = :b",
        a=SLOT["slot_start"],
        b=SLOT["slot_end"],
    )
    moved = "cancelling it and making a new one"
    _refused(test_engine, moved, "UPDATE node_appointments SET slot_end = now()")
    _refused(test_engine, moved, "UPDATE node_appointments SET status = 'requested'")
    _run(test_engine, "UPDATE node_appointments SET booking_ref = 'DEMO-2'")
    move = "UPDATE nodes SET location_id = :l WHERE id = :i"
    place = _location(test_engine)
    _refused(test_engine, "cancel it before moving the node", move, l=place, i=node)
    _run(test_engine, CANCEL, i=booking)
    _run(test_engine, move, l=place, i=node)
    _refused(test_engine, moved, "UPDATE node_appointments SET booking_ref = 'DEMO-3'")
    _refused(test_engine, "cancelled, not deleted", "DELETE FROM node_appointments")
    _book(test_engine, node, user, **SLOT, status="booked", booking_ref="DEMO-4")


def test_the_old_booking_stays_until_the_new_one_is_confirmed(
    test_engine: Engine, user: uuid.UUID
) -> None:
    node = _node(test_engine)
    booked = {**SLOT, "status": "booked"}
    old = _book(test_engine, node, user, **booked, booking_ref="DEMO-1")
    replaces = "a new request replaces the booking"
    for wrong in ({}, booked | {"booking_ref": "DEMO-2"}):
        with pytest.raises(Exception, match=replaces):
            _book(test_engine, node, user, **wrong)
    with pytest.raises(Exception, match="a booking of the same node"):
        _book(test_engine, _node(test_engine), user, replaces_id=old)
    _violates(
        "uq_node_appointments_booked",
        _book,
        test_engine,
        node,
        user,
        **booked,
        booking_ref="DEMO-2",
        replaces_id=old,
    )
    new = _book(test_engine, node, user, replaces_id=old)
    with pytest.raises(Exception, match="has an open request"):
        _book(test_engine, node, user, replaces_id=old)
    _refused(test_engine, "making a new one", "UPDATE node_appointments SET replaces_id = NULL")

    confirm = (
        "UPDATE node_appointments SET status = 'booked', booking_ref = 'DEMO-2',"
        " slot_start = :a, slot_end = :b WHERE id = :i"
    )
    values = {"a": SLOT["slot_start"], "b": SLOT["slot_end"], "i": new}
    _violates("uq_node_appointments_booked", _run, test_engine, confirm, **values)
    with test_engine.begin() as conn:
        conn.execute(text(CANCEL), {"i": old})
        conn.execute(text(confirm), values)
        rows = conn.execute(
            text("SELECT id, status, replaces_id, cancel_reason FROM node_appointments")
        ).all()
    assert {tuple(r) for r in rows} == {
        (old, "cancelled", None, "Demo: moved"),
        (new, "booked", old, None),
    }


def test_a_place_that_refuses_the_move_leaves_the_old_booking(
    test_engine: Engine, user: uuid.UUID
) -> None:
    node = _node(test_engine)
    old = _book(test_engine, node, user, **SLOT, status="booked", booking_ref="DEMO-1")
    _run(test_engine, CANCEL, i=_book(test_engine, node, user, replaces_id=old))
    _book(test_engine, node, user, replaces_id=old)  # another time is asked for


def test_two_bookings_of_one_node_wait_for_each_other(test_engine: Engine, user: uuid.UUID) -> None:
    """No partial index stops a booked row and an unrelated request: the lock on the Node does."""
    node = _node(test_engine)
    errors: list[Exception] = []

    def request() -> None:
        try:
            _book(test_engine, node, user)
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=request)
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO node_appointments (node_id, channel, created_by, status, booking_ref,"
                " slot_start, slot_end) VALUES (:n, 'portal', :u, 'booked', 'DEMO-1', :a, :b)"
            ),
            {"n": node, "u": user, "a": SLOT["slot_start"], "b": SLOT["slot_end"]},
        )
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive()  # waits for this transaction
    thread.join(timeout=10)
    assert len(errors) == 1 and "a new request replaces the booking" in str(errors[0])


def test_booking_rejections(test_engine: Engine, user: uuid.UUID) -> None:
    node = _node(test_engine)
    for constraint, values in (
        ("ck_node_appointments_slot", {"slot_start": NOW}),
        ("ck_node_appointments_slot", {"slot_start": NOW, "slot_end": NOW.replace(hour=7)}),
        ("ck_node_appointments_booked", {**SLOT, "status": "booked"}),
        ("ck_node_appointments_channel", {"channel": "fax"}),
        ("ck_node_appointments_cancel_complete", {"status": "cancelled"}),
    ):
        _violates(constraint, _book, test_engine, node, user, **values)


# --- Node instructions and nicknames


def test_node_instructions(test_engine: Engine) -> None:
    _node(test_engine, notice_channel="call", notice_when="1 h before")
    _violates("ck_nodes_notice_channel", _node, test_engine, notice_channel="fax")
    _violates("ck_nodes_notice_channel_given", _node, test_engine, notice_when="1 h before")
    _violates("ck_locations_nickname_not_blank", _location, test_engine, nickname=" ")


def _put(engine: Engine, table: str, **values: Any) -> None:
    sql = f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join(f':{k}' for k in values)})"
    _run(engine, sql, **values)


def test_each_trailer_and_compartment_has_its_own_instructions(test_engine: Engine) -> None:
    """Leave the empty one in row 3 and fetch the loaded one from spot 12: one stop, two trips."""
    node = _node(test_engine)
    empty, loaded = (_insert(test_engine, "trips", status="draft") for _ in range(2))
    _put(test_engine, "node_trips", node_id=node, trip_id=empty, parking_spot="Row 3")
    loaded_here = {"node_id": node, "trip_id": loaded}
    _put(test_engine, "node_trips", **loaded_here, parking_spot="Spot 12", cooling_unit_on=True)
    zones = "node_trip_temperatures"
    for number, setpoint in ((1, "-20.0"), (2, "5.0")):
        _put(
            test_engine,
            zones,
            **loaded_here,
            compartment_number=number,
            temp_setpoint_c=setpoint,
        )
    third = {**loaded_here, "compartment_number": 3}
    _violates("ck_node_trip_temperatures_given", _put, test_engine, zones, **third)
    _violates(
        "ck_node_trip_temperatures_compartment",
        _put,
        test_engine,
        zones,
        **{**third, "compartment_number": 0},
        temp_setpoint_c="2.0",
    )
    _violates(
        "fk_node_trip_temperatures_node_trip",
        _put,
        test_engine,
        zones,
        node_id=_node(test_engine),
        trip_id=loaded,
        compartment_number=1,
        temp_setpoint_c="2.0",
    )
    _violates(
        "ck_node_trips_parking_spot_not_blank",
        _put,
        test_engine,
        "node_trips",
        node_id=_node(test_engine),
        trip_id=loaded,
        parking_spot=" ",
    )


# --- actual values are emptied only with a reason in the change log


@pytest.mark.parametrize(
    ("entity", "field"),
    [
        ("node", "actual_arrival_at"),
        ("node", "actual_departure_at"),
        ("leg", "departed_at"),
        ("leg", "arrived_at"),
        ("leg", "actual_km"),
    ],
)
def test_emptying_an_actual_value_needs_a_reason(
    test_engine: Engine, user: uuid.UUID, entity: str, field: str
) -> None:
    value: Any = "80.5" if field == "actual_km" else NOW
    if entity == "node":
        row = _node(test_engine, **{field: value})
    else:
        row = _leg(test_engine, _node(test_engine), _node(test_engine), **{field: value})
    empty = f"UPDATE {entity}s SET {field} = NULL WHERE id = :i"
    log = (
        "INSERT INTO audit_log (entity_type, entity_id, action, field, old_value, new_value,"
        " reason, changed_by, request_id) VALUES (:e, :i, 'update', :f, '\"x\"', 'null', :r, :u,"
        " gen_random_uuid())"
    )
    entry = {"e": entity, "i": row, "f": field, "u": user}
    needs = "needs a reason in the change log"
    _refused(test_engine, needs, empty, i=row)
    # an earlier entry, one of another field and one without a reason do not do
    _run(test_engine, log, **entry, r="Demo: earlier")
    _refused(test_engine, needs, empty, i=row)
    for wrong in ({"r": None}, {"r": "Demo", "f": "note"}):
        with pytest.raises(Exception, match=needs), test_engine.begin() as conn:
            conn.execute(text(empty), {"i": row})
            conn.execute(text(log), {**entry, **wrong})
    with test_engine.begin() as conn:
        conn.execute(text(empty), {"i": row})
        conn.execute(text(log), {**entry, "r": "Demo: wrong trip"})


# --- a trip's hold reaches its orders


def test_a_trips_hold_shows_on_its_orders(
    test_engine: Engine, user: uuid.UUID, stop: dict[str, Any]
) -> None:
    order, trip = stop["order_id"], stop["trip_id"]
    customer = uuid.uuid4()  # no holds on the parties
    _hold(test_engine, user, trip_id=trip)
    _hold(test_engine, user, trip_id=_insert(test_engine, "trips", status="draft"))
    with Session(test_engine) as session:
        assert trips_of_orders(session, [order]) == {order: {trip}}
        found = effective_holds(session, order, {"customer_id": customer})
        assert [(e.origin, e.hold.trip_id) for e in found] == [(HoldOrigin.TRIP, trip)]
    _run(test_engine, "UPDATE trips SET status = 'cancelled' WHERE id = :i", i=trip)
    with Session(test_engine) as session:
        assert effective_holds(session, order, {"customer_id": customer}) == []
