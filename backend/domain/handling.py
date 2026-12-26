"""Handling events of an order at a Node (D16, D41, D59, D118). Pure domain module.

Events are never changed or removed (rule 9): a wrong one is reversed by a counter entry that
points at it, and a corrected one is recorded as a new event. An event is effective until it is
reversed. Planned times are not stored on events; they are read from the Node (D118).

- IOP: the goods are received for transport, once per order. IOD: they are handed over, once per
  order; after it the order can be invoiced (D16). POD: the proof of the delivery.
- LOAD / UNLOAD: into or out of a load unit, any number of times (cross dock). With a quantity the
  event covers that many packages, without one the whole order.
- PRECOOL_CONFIRMED: the load unit was at its temperature before loading (D47).

Derived events (D118): when the packages loaded at one Node onto one trip add up to the whole
order, the system records the order's LOAD itself, likewise UNLOAD. When an event it was derived
from is reversed, so is the derived one. An order whose package count is unknown (an FTL order may
lack it, D143) gets no derived events: missing is not zero.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from domain.trip_vocabulary import OrderAction


class HandlingEventType(StrEnum):
    IOP = "iop"
    LOAD = "load"
    UNLOAD = "unload"
    IOD = "iod"
    POD = "pod"
    PRECOOL_CONFIRMED = "precool_confirmed"


class HandlingSource(StrEnum):
    MANUAL = "manual"  # a planner, also when the consignee reports an unloading without a driver
    DRIVER = "driver"
    DERIVED = "derived"


# The planned handling (`order_nodes.action`) that an event realises.
ACTION_BY_TYPE: dict[HandlingEventType, OrderAction] = {
    HandlingEventType.IOP: OrderAction.LOAD,
    HandlingEventType.LOAD: OrderAction.LOAD,
    HandlingEventType.PRECOOL_CONFIRMED: OrderAction.LOAD,
    HandlingEventType.UNLOAD: OrderAction.UNLOAD,
    HandlingEventType.IOD: OrderAction.UNLOAD,
    HandlingEventType.POD: OrderAction.UNLOAD,
}

# Packages and pallets are counted when goods move in or out of a load unit (D59).
COUNTED_TYPES: frozenset[HandlingEventType] = frozenset(
    {HandlingEventType.LOAD, HandlingEventType.UNLOAD}
)

# Once per order and in this order: a delivery needs a pickup and a proof needs a delivery.
_MILESTONES = (HandlingEventType.IOP, HandlingEventType.IOD, HandlingEventType.POD)


@dataclass(frozen=True)
class HandlingEvent:
    """The part of a `handling_events` row the rules read; all events of one order."""

    id: uuid.UUID
    event_type: HandlingEventType
    node_id: uuid.UUID
    trip_id: uuid.UUID
    occurred_at: datetime
    source: HandlingSource = HandlingSource.MANUAL
    quantity: int | None = None
    derived_from_ids: tuple[uuid.UUID, ...] = ()
    reversal_of_id: uuid.UUID | None = None


def effective_events(events: Sequence[HandlingEvent]) -> list[HandlingEvent]:
    """The events that count: neither reversed nor reversals themselves."""
    reversed_ids = {e.reversal_of_id for e in events if e.reversal_of_id is not None}
    return [e for e in events if e.reversal_of_id is None and e.id not in reversed_ids]


def is_picked_up(events: Sequence[HandlingEvent]) -> bool:
    return any(e.event_type is HandlingEventType.IOP for e in effective_events(events))


def is_delivered(events: Sequence[HandlingEvent]) -> bool:
    """The delivery to the consignee (IOD); unloading at a terminal is not one."""
    return any(e.event_type is HandlingEventType.IOD for e in effective_events(events))


class HandlingProblem(StrEnum):
    ALREADY_RECORDED = "already_recorded"  # a second IOP, IOD or POD of the order
    PREVIOUS_MISSING = "previous_missing"  # IOD without IOP, POD without IOD
    # Reversing IOP while the loading at the pickup or IOD stands, or IOD while POD stands.
    LATER_EXISTS = "later_exists"
    WRONG_PLACE = "wrong_place"  # IOP elsewhere than the pickup, IOD or POD than the delivery
    BEFORE_PREVIOUS = "before_previous"  # a delivery timed before the pickup
    ALREADY_REVERSED = "already_reversed"
    IS_REVERSAL = "is_reversal"  # a reversal is not reversed: record the event again
    DERIVED = "derived"  # reversed through the events it was derived from


class HandlingNotAllowed(ValueError):
    code = "handling_not_allowed"

    def __init__(self, problem: HandlingProblem) -> None:
        super().__init__(f"the event cannot be recorded: {problem.value}")
        self.problem = problem


def ensure_can_record(
    events: Sequence[HandlingEvent],
    event_type: HandlingEventType,
    occurred_at: datetime,
    *,
    at_order_place: bool,
) -> None:
    """Raise HandlingNotAllowed when a new event breaks the order of the milestones.

    `at_order_place`: the Node is at the order's pickup place (IOP) or delivery place (IOD, POD).
    Loading and unloading at a terminal on the way are LOAD and UNLOAD only (D16, D151).
    """
    if event_type not in _MILESTONES:
        return
    if not at_order_place:
        raise HandlingNotAllowed(HandlingProblem.WRONG_PLACE)
    recorded = {e.event_type: e for e in effective_events(events)}
    if event_type in recorded:
        raise HandlingNotAllowed(HandlingProblem.ALREADY_RECORDED)
    index = _MILESTONES.index(event_type)
    if index > 0:
        previous = recorded.get(_MILESTONES[index - 1])
        if previous is None:
            raise HandlingNotAllowed(HandlingProblem.PREVIOUS_MISSING)
        if occurred_at.timestamp() < previous.occurred_at.timestamp():
            raise HandlingNotAllowed(HandlingProblem.BEFORE_PREVIOUS)


def ensure_can_reverse(events: Sequence[HandlingEvent], target: HandlingEvent) -> None:
    """Raise HandlingNotAllowed when a person cannot reverse the event."""
    if target.reversal_of_id is not None:
        raise HandlingNotAllowed(HandlingProblem.IS_REVERSAL)
    if target.source is HandlingSource.DERIVED:
        raise HandlingNotAllowed(HandlingProblem.DERIVED)
    effective = effective_events(events)
    if target.id not in {e.id for e in effective}:
        raise HandlingNotAllowed(HandlingProblem.ALREADY_REVERSED)
    if target.event_type in _MILESTONES:
        later = _MILESTONES[_MILESTONES.index(target.event_type) + 1 :]
        loaded = target.event_type is HandlingEventType.IOP and any(
            e.event_type is HandlingEventType.LOAD and e.node_id == target.node_id
            for e in effective
        )
        if loaded or any(e.event_type in later for e in effective):
            raise HandlingNotAllowed(HandlingProblem.LATER_EXISTS)


def pickup_is_unrecorded(events: Sequence[HandlingEvent], pickup_node_ids: set[uuid.UUID]) -> bool:
    """The goods are loaded at the pickup but IOP is missing: propose recording it (rule 8)."""
    return not is_picked_up(events) and any(
        e.event_type is HandlingEventType.LOAD and e.node_id in pickup_node_ids
        for e in effective_events(events)
    )


@dataclass(frozen=True)
class DerivedReversal:
    """Reverse a derived event, because the reversals `caused_by` took its ground away."""

    target: HandlingEvent
    caused_by: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class DerivedEvent:
    """Record the order's LOAD or UNLOAD at a Node: every package is handled."""

    event_type: HandlingEventType
    node_id: uuid.UUID
    trip_id: uuid.UUID
    occurred_at: datetime
    quantity: int
    derived_from_ids: tuple[uuid.UUID, ...]


def reversals_to_derive(events: Sequence[HandlingEvent]) -> list[DerivedReversal]:
    """The derived events that stand on a reversed event (D118)."""
    reversal_by_target = {e.reversal_of_id: e.id for e in events if e.reversal_of_id is not None}
    result = []
    for event in effective_events(events):
        causes = tuple(
            reversal_by_target[source]
            for source in event.derived_from_ids
            if source in reversal_by_target
        )
        if causes:
            result.append(DerivedReversal(event, causes))
    return result


def events_to_derive(
    events: Sequence[HandlingEvent], order_packages: int | None
) -> list[DerivedEvent]:
    """The LOAD and UNLOAD events the recorded packages add up to (D118).

    Call it after the reversals of `reversals_to_derive` are recorded: packages that still add up
    then give a new derived event. More packages than ordered also complete the handling; the
    surplus is a deviation of its own.
    """
    if order_packages is None or order_packages <= 0:
        return []
    groups: dict[tuple[HandlingEventType, uuid.UUID, uuid.UUID], list[HandlingEvent]] = {}
    for event in effective_events(events):
        if event.event_type in COUNTED_TYPES:
            groups.setdefault((event.event_type, event.node_id, event.trip_id), []).append(event)
    result = []
    for (event_type, node_id, trip_id), group in groups.items():
        if any(e.source is HandlingSource.DERIVED or e.quantity is None for e in group):
            continue  # the whole order is recorded already
        if sum(e.quantity or 0 for e in group) < order_packages:
            continue
        result.append(
            DerivedEvent(
                event_type,
                node_id,
                trip_id,
                occurred_at=max(e.occurred_at for e in group),
                quantity=order_packages,
                derived_from_ids=tuple(e.id for e in group),
            )
        )
    return result


@dataclass(frozen=True)
class HandledPackages:
    """The packages moved at a Node on a trip. `quantity` is None when an event covers the whole
    order and the order's package count is unknown."""

    quantity: int | None
    whole_order: bool


def handled_packages(
    events: Sequence[HandlingEvent],
    event_type: HandlingEventType,
    node_id: uuid.UUID,
    trip_id: uuid.UUID,
    order_packages: int | None,
) -> HandledPackages:
    """What was loaded or unloaded at a Node. Derived events are left out: they repeat the
    packages of their sources. A shortage (20 loaded, 18 unloaded) shows as a difference of two
    results; it does not stop IOD. `whole_order` tells that recording more would count twice."""
    if event_type not in COUNTED_TYPES:
        raise ValueError("packages are counted when they are loaded or unloaded")
    found = [
        e
        for e in effective_events(events)
        if e.event_type is event_type
        and e.node_id == node_id
        and e.trip_id == trip_id
        and e.source is not HandlingSource.DERIVED
    ]
    if any(e.quantity is None for e in found):
        return HandledPackages(order_packages, True)
    total = sum(e.quantity or 0 for e in found)
    return HandledPackages(total, order_packages is not None and total >= order_packages > 0)


def order_packages(quantities: Iterable[int | None]) -> int | None:
    """The order's package count over its lines, or None when any line lacks it (or no lines)."""
    values = list(quantities)
    if not values or any(q is None for q in values):
        return None
    return sum(q for q in values if q is not None)
