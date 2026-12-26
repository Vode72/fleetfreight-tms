"""An order's state from its trips (R3, D14, D50, D151). Pure domain module.

An order may travel on several trips (cross dock) and a trip carries several orders, so the state
is derived from all the order's trips and handling events, not copied from one trip:

- open: on no trip (a cancelled trip does not count);
- routed: on a trip, but the route is not whole or some trip is still a draft;
- planned: the trips carry the order from pickup to delivery and all are at least planned;
- in_transit: picked up (the first IOP). A trip under way is not enough: its first empty leg must
  not stop an order that is not loaded yet from being cancelled (D50);
- delivered: the final delivery is recorded (the last IOD); unloading at a terminal is not.

Places are compared as given: a caller that uses sub-locations passes the place both trips share.
An order that travels in two parts at once is split into two orders first (D22).

A reversed event (rule 9) moves the order back the same way.
"""

from collections.abc import Hashable, Sequence
from dataclasses import dataclass

from domain.order_states import OrderStatus
from domain.trip_states import PLANNED_STATES, TripStatus


@dataclass(frozen=True)
class Carriage:
    """The order on one trip: where it is loaded and where it is unloaded (None = not planned)."""

    trip_status: TripStatus
    loaded_at: Hashable | None
    unloaded_at: Hashable | None


def route_is_whole(carriages: Sequence[Carriage], pickup: Hashable, delivery: Hashable) -> bool:
    """Whether the carriages, in travel order, take the order from its pickup place to its
    delivery place, each starting where the one before ended."""
    at: Hashable | None = pickup
    for carriage in carriages:
        if carriage.loaded_at is None or carriage.loaded_at != at:
            return False
        at = carriage.unloaded_at
    return bool(carriages) and at is not None and at == delivery


def derive_status(
    carriages: Sequence[Carriage],
    *,
    pickup: Hashable,
    delivery: Hashable,
    picked_up: bool,
    delivered: bool,
) -> OrderStatus:
    """The state the order should have. `picked_up` and `delivered` leave reversed events out."""
    if delivered and not picked_up:
        raise ValueError("an order is delivered only after it is picked up")
    if delivered:
        return OrderStatus.DELIVERED
    if picked_up:
        return OrderStatus.IN_TRANSIT
    active = [c for c in carriages if c.trip_status is not TripStatus.CANCELLED]
    if not active:
        return OrderStatus.OPEN
    if route_is_whole(active, pickup, delivery) and all(
        c.trip_status in PLANNED_STATES for c in active
    ):
        return OrderStatus.PLANNED
    return OrderStatus.ROUTED


_CHAIN = (
    OrderStatus.OPEN,
    OrderStatus.ROUTED,
    OrderStatus.PLANNED,
    OrderStatus.IN_TRANSIT,
    OrderStatus.DELIVERED,
)


class NotDerived(ValueError):
    """The order's state does not follow its trips: not confirmed yet, invoiced or closed."""

    code = "status_not_derived"


def progress_path(current: OrderStatus, target: OrderStatus) -> list[OrderStatus]:
    """The states to go through one by one from the current state to the derived one, so that
    each step is a transition of its own in the change log. Empty when nothing changes."""
    if current not in _CHAIN or target not in _CHAIN:
        raise NotDerived(f"{current.value} -> {target.value} does not follow the order's trips")
    start, end = _CHAIN.index(current), _CHAIN.index(target)
    if end >= start:
        return list(_CHAIN[start + 1 : end + 1])
    return list(reversed(_CHAIN[end:start]))
