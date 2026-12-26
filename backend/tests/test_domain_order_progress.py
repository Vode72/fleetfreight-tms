"""An order's state from its trips and events (R3, D14, D50, D151)."""

from collections.abc import Sequence

import pytest

from domain.order_progress import Carriage, NotDerived, derive_status, progress_path
from domain.order_states import OrderStatus, can_transition, return_transition
from domain.trip_states import TripStatus

S = OrderStatus
T = TripStatus


def _status(
    carriages: Sequence[Carriage], picked_up: bool = False, delivered: bool = False
) -> OrderStatus:
    return derive_status(
        carriages, pickup="A", delivery="B", picked_up=picked_up, delivered=delivered
    )


def test_one_trip() -> None:
    assert _status([]) is S.OPEN
    assert _status([Carriage(T.DRAFT, "A", "B")]) is S.ROUTED
    assert _status([Carriage(T.PLANNED, "A", "B")]) is S.PLANNED
    assert _status([Carriage(T.PLANNED, "A", None)]) is S.ROUTED
    assert _status([Carriage(T.PLANNED, "A", "terminal")]) is S.ROUTED


def test_a_trip_under_way_does_not_mean_that_the_order_is_loaded() -> None:
    assert _status([Carriage(T.IN_PROGRESS, "A", "B")]) is S.PLANNED
    assert _status([Carriage(T.IN_PROGRESS, "A", "B")], picked_up=True) is S.IN_TRANSIT


def test_a_cross_dock_needs_both_trips() -> None:
    first, second = Carriage(T.CONFIRMED, "A", "X"), Carriage(T.PLANNED, "X", "B")
    assert _status([first, second]) is S.PLANNED
    assert _status([first]) is S.ROUTED
    assert _status([first, Carriage(T.DRAFT, "X", "B")]) is S.ROUTED
    assert _status([first, Carriage(T.PLANNED, "Y", "B")]) is S.ROUTED
    # unloaded at the terminal: still on its way
    assert _status([first, second], picked_up=True) is S.IN_TRANSIT
    assert _status([first, second], picked_up=True, delivered=True) is S.DELIVERED


def test_a_cancelled_trip_frees_the_order_only_if_it_has_no_other() -> None:
    cancelled = Carriage(T.CANCELLED, "A", "B")
    assert _status([cancelled]) is S.OPEN
    assert _status([cancelled, Carriage(T.PLANNED, "A", "B")]) is S.PLANNED


def test_delivered_without_a_pickup_is_broken_input() -> None:
    with pytest.raises(ValueError):
        _status([], delivered=True)


def test_every_step_of_a_path_is_an_allowed_transition() -> None:
    chain = (S.OPEN, S.ROUTED, S.PLANNED, S.IN_TRANSIT, S.DELIVERED)
    for start in chain:
        for end in chain:
            path = progress_path(start, end)
            assert (path[-1] if path else start) is end
            forward = chain.index(end) > chain.index(start)
            current = start
            for step in path:
                if forward:
                    assert can_transition(current, step)
                else:
                    assert return_transition(current, step) is step
                current = step
    assert progress_path(S.PLANNED, S.OPEN) == [S.ROUTED, S.OPEN]


@pytest.mark.parametrize("current", [S.DRAFT, S.QUOTE, S.INVOICED, S.CANCELLED, S.REJECTED])
def test_other_states_do_not_follow_the_trips(current: OrderStatus) -> None:
    with pytest.raises(NotDerived):
        progress_path(current, S.PLANNED)
