"""Handling events: milestones, reversals and derived events (D16, D118)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from domain.handling import (
    HandledPackages,
    HandlingEvent,
    HandlingEventType,
    HandlingNotAllowed,
    HandlingProblem,
    HandlingSource,
    effective_events,
    ensure_can_record,
    ensure_can_reverse,
    events_to_derive,
    handled_packages,
    is_delivered,
    is_picked_up,
    order_packages,
    pickup_is_unrecorded,
    reversals_to_derive,
)

T = HandlingEventType
P = HandlingProblem
NODE, OTHER_NODE, TRIP = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
START = datetime(2026, 12, 14, 8, tzinfo=UTC)


def _event(
    event_type: T, quantity: int | None = None, minutes: int = 0, **kw: object
) -> HandlingEvent:
    values: dict[str, object] = {"node_id": NODE, "trip_id": TRIP, **kw}
    return HandlingEvent(
        uuid.uuid4(),
        event_type,
        occurred_at=START + timedelta(minutes=minutes),
        quantity=quantity,
        **values,  # type: ignore[arg-type]
    )


def _reverse(event: HandlingEvent) -> HandlingEvent:
    return _event(event.event_type, event.quantity, 60, reversal_of_id=event.id)


def _record(events: list[HandlingEvent], event_type: T, at_order_place: bool = True) -> None:
    ensure_can_record(events, event_type, START, at_order_place=at_order_place)


def _problem(check: object, *args: object) -> HandlingProblem:
    with pytest.raises(HandlingNotAllowed) as error:
        check(*args)  # type: ignore[operator]
    return error.value.problem


def test_the_milestones_follow_each_other() -> None:
    iop, iod, pod = _event(T.IOP), _event(T.IOD), _event(T.POD)
    assert _problem(_record, [], T.IOD) is P.PREVIOUS_MISSING
    assert _problem(_record, [iop], T.POD) is P.PREVIOUS_MISSING
    assert _problem(_record, [iop], T.IOP) is P.ALREADY_RECORDED
    _record([iop], T.IOD)
    _record([iop, iod], T.POD)
    # loading and unloading repeat on the way (cross dock)
    _record([_event(T.LOAD)], T.LOAD)
    assert _problem(ensure_can_reverse, [iop, iod], iop) is P.LATER_EXISTS
    assert _problem(ensure_can_reverse, [iop, iod, pod], iod) is P.LATER_EXISTS
    ensure_can_reverse([iop, iod, pod], pod)


def test_a_reversed_event_no_longer_counts_and_can_be_recorded_again() -> None:
    iop, iod = _event(T.IOP), _event(T.IOD)
    events = [iop, iod]
    assert is_picked_up(events) and is_delivered(events)
    events.append(_reverse(iod))
    assert is_picked_up(events) and not is_delivered(events)
    assert effective_events(events) == [iop]
    _record(events, T.IOD)
    assert _problem(ensure_can_reverse, events, iod) is P.ALREADY_REVERSED
    assert _problem(ensure_can_reverse, events, events[2]) is P.IS_REVERSAL


def test_a_terminal_is_neither_the_pickup_nor_the_delivery() -> None:
    iop = _event(T.IOP)
    assert _problem(_record, [], T.IOP, False) is P.WRONG_PLACE
    assert _problem(_record, [iop], T.IOD, False) is P.WRONG_PLACE
    _record([iop], T.UNLOAD, False)
    _record([iop], T.LOAD, False)


def test_a_delivery_is_not_before_the_pickup() -> None:
    assert _problem(_record, [_event(T.IOP, minutes=1)], T.IOD) is P.BEFORE_PREVIOUS


def test_the_pickup_stays_while_the_goods_are_on_board() -> None:
    iop, load = _event(T.IOP), _event(T.LOAD)
    assert _problem(ensure_can_reverse, [iop, load], iop) is P.LATER_EXISTS
    ensure_can_reverse([iop, load, _reverse(load)], iop)
    ensure_can_reverse([iop, _event(T.LOAD, node_id=OTHER_NODE)], iop)
    assert pickup_is_unrecorded([load], {NODE})
    assert not pickup_is_unrecorded([load], {OTHER_NODE})
    assert not pickup_is_unrecorded([load, iop], {NODE})


def test_packages_are_counted_once() -> None:
    first, second = _event(T.LOAD, 12), _event(T.LOAD, 8)
    derived = _event(
        T.LOAD, 20, source=HandlingSource.DERIVED, derived_from_ids=(first.id, second.id)
    )
    events = [first, second, derived, _event(T.UNLOAD, 18, node_id=OTHER_NODE)]
    assert handled_packages(events, T.LOAD, NODE, TRIP, 20) == HandledPackages(20, True)
    # two are missing at the delivery
    assert handled_packages(events, T.UNLOAD, OTHER_NODE, TRIP, 20) == HandledPackages(18, False)
    whole = [_event(T.LOAD)]
    assert handled_packages(whole, T.LOAD, NODE, TRIP, 20) == HandledPackages(20, True)
    assert handled_packages(whole, T.LOAD, NODE, TRIP, None) == HandledPackages(None, True)
    assert handled_packages([], T.LOAD, NODE, TRIP, 20) == HandledPackages(0, False)
    with pytest.raises(ValueError):
        handled_packages(events, T.IOP, NODE, TRIP, 20)


def test_unloading_at_a_terminal_is_no_delivery() -> None:
    assert not is_delivered([_event(T.IOP), _event(T.LOAD), _event(T.UNLOAD)])


def test_packages_that_add_up_give_the_orders_loading() -> None:
    first, second = _event(T.LOAD, 12), _event(T.LOAD, 8, 40)
    assert events_to_derive([first], 20) == []
    (derived,) = events_to_derive([first, second], 20)
    assert (derived.event_type, derived.node_id, derived.quantity) == (T.LOAD, NODE, 20)
    assert derived.occurred_at == second.occurred_at
    assert derived.derived_from_ids == (first.id, second.id)


def test_nothing_is_derived_from_unknown_counts_or_other_nodes() -> None:
    whole = [_event(T.LOAD, 20)]
    assert events_to_derive(whole, None) == []
    # the order is on record already as a whole
    assert events_to_derive([*whole, _event(T.LOAD)], 20) == []
    split = [_event(T.UNLOAD, 10), _event(T.UNLOAD, 10, node_id=OTHER_NODE)]
    assert events_to_derive(split, 20) == []
    assert events_to_derive([_event(T.LOAD, 10), _event(T.UNLOAD, 10)], 20) == []
    assert order_packages([12, 8]) == 20
    assert order_packages([12, None]) is None and order_packages([]) is None


def test_reversing_a_source_reverses_the_derived_event() -> None:
    first, second = _event(T.LOAD, 12), _event(T.LOAD, 8)
    derived = _event(
        T.LOAD, 20, source=HandlingSource.DERIVED, derived_from_ids=(first.id, second.id)
    )
    events = [first, second, derived]
    assert events_to_derive(events, 20) == []  # once is enough
    assert reversals_to_derive(events) == []
    assert _problem(ensure_can_reverse, events, derived) is P.DERIVED

    reversal = _reverse(second)
    events.append(reversal)
    (follow_up,) = reversals_to_derive(events)
    assert follow_up.target is derived and follow_up.caused_by == (reversal.id,)
    events.append(
        _event(
            T.LOAD,
            20,
            source=HandlingSource.DERIVED,
            derived_from_ids=follow_up.caused_by,
            reversal_of_id=derived.id,
        )
    )
    assert reversals_to_derive(events) == [] and events_to_derive(events, 20) == []
    # the right count is recorded: the loading is complete again
    events.append(_event(T.LOAD, 8, 90))
    assert len(events_to_derive(events, 20)) == 1
