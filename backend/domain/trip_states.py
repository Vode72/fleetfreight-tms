"""Trip state chain (D50, D53). Pure domain module.

    draft -> planned -> confirmed -> in_progress -> loads_delivered -> closed
    draft, planned, confirmed -> cancelled

- A trip leaves planned and confirmed for cancelled only while none of its legs is realised and
  none of its Jobs is under way on this trip (D50); a draft may be cancelled too (D53).
- loads_delivered -> in_progress is the only way back: a reversed delivery (rule 9). There is no
  confirmed -> planned: a confirmed trip is changed in correction mode (D97).
- The code `TR-000123` is given at the first confirmation (D146). A trip cancelled after that
  keeps it, one cancelled before never had one.

A forbidden transition raises `ForbiddenTripTransition`, which the API turns into 409.
"""

from collections.abc import Sequence
from enum import StrEnum


class TripStatus(StrEnum):
    DRAFT = "draft"
    PLANNED = "planned"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    LOADS_DELIVERED = "loads_delivered"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class ForbiddenTripTransition(ValueError):
    code = "forbidden_transition"

    def __init__(self, current: TripStatus, target: TripStatus) -> None:
        super().__init__(f"a trip cannot go from {current.value} to {target.value}")
        self.current = current
        self.target = target


class PlanningBlock(StrEnum):
    """Why a draft trip cannot be planned yet."""

    NO_ORDER = "no_order"  # every trip has an order (D54)
    NO_LEGS = "no_legs"
    BROKEN_CHAIN = "broken_chain"
    # an order is unloaded without being loaded, or never unloaded (trip_chain.orders_on_board)
    BROKEN_LOAD = "broken_load"
    LOAD_UNIT_MISSING = "load_unit_missing"  # allowed only in a draft and a tractor transfer (D52)


class PlanningBlocked(ValueError):
    code = "planning_blocked"

    def __init__(self, blocks: Sequence[PlanningBlock]) -> None:
        super().__init__(f"the trip cannot be planned: {', '.join(b.value for b in blocks)}")
        self.blocks = tuple(blocks)


class CancellationBlock(StrEnum):
    LEG_REALISED = "leg_realised"
    JOB_IN_PROGRESS = "job_in_progress"
    HANDLED = "handled"  # goods are loaded, also into a trailer waiting without a tractor


class CancellationBlocked(ValueError):
    code = "cancellation_blocked"

    def __init__(self, blocks: Sequence[CancellationBlock]) -> None:
        super().__init__(f"the trip cannot be cancelled: {', '.join(b.value for b in blocks)}")
        self.blocks = tuple(blocks)


# States that always have a code; a cancelled trip may have one or not (D146).
CODE_STATES: frozenset[TripStatus] = frozenset(
    {
        TripStatus.CONFIRMED,
        TripStatus.IN_PROGRESS,
        TripStatus.LOADS_DELIVERED,
        TripStatus.CLOSED,
    }
)
NO_CODE_STATES: frozenset[TripStatus] = frozenset({TripStatus.DRAFT, TripStatus.PLANNED})

# A trip that plans its orders firmly enough for the order to be Planned.
PLANNED_STATES: frozenset[TripStatus] = CODE_STATES | {TripStatus.PLANNED}

_ALLOWED: dict[TripStatus, frozenset[TripStatus]] = {
    TripStatus.DRAFT: frozenset({TripStatus.PLANNED, TripStatus.CANCELLED}),
    TripStatus.PLANNED: frozenset({TripStatus.CONFIRMED, TripStatus.CANCELLED}),
    TripStatus.CONFIRMED: frozenset({TripStatus.IN_PROGRESS, TripStatus.CANCELLED}),
    TripStatus.IN_PROGRESS: frozenset({TripStatus.LOADS_DELIVERED}),
    TripStatus.LOADS_DELIVERED: frozenset({TripStatus.CLOSED, TripStatus.IN_PROGRESS}),
    TripStatus.CLOSED: frozenset(),
    TripStatus.CANCELLED: frozenset(),
}


def can_transition(current: TripStatus, target: TripStatus) -> bool:
    return target in _ALLOWED[current]


def transition(current: TripStatus, target: TripStatus) -> TripStatus:
    if not can_transition(current, target):
        raise ForbiddenTripTransition(current, target)
    return target


def assigns_trip_code(current: TripStatus, target: TripStatus) -> bool:
    """The first confirmation gives the code (D146)."""
    return current is TripStatus.PLANNED and target is TripStatus.CONFIRMED


def planning_blocks(
    *,
    orders: int,
    legs: int,
    chain_ok: bool,
    load_ok: bool,
    has_load_unit: bool,
    tractor_transfer: bool,
) -> tuple[PlanningBlock, ...]:
    """What stops draft -> planned. A tractor transfer is a trip whose every leg is driven
    without a load unit; only it may be planned without one (chapter 3, `trips`)."""
    blocks: list[PlanningBlock] = []
    if orders == 0:
        blocks.append(PlanningBlock.NO_ORDER)
    if legs == 0:
        blocks.append(PlanningBlock.NO_LEGS)
    elif not chain_ok:
        blocks.append(PlanningBlock.BROKEN_CHAIN)
    if orders and legs and not load_ok:
        blocks.append(PlanningBlock.BROKEN_LOAD)
    if not has_load_unit and not (tractor_transfer and legs > 0):
        blocks.append(PlanningBlock.LOAD_UNIT_MISSING)
    return tuple(blocks)


def plan(current: TripStatus, blocks: Sequence[PlanningBlock]) -> TripStatus:
    target = transition(current, TripStatus.PLANNED)
    if blocks:
        raise PlanningBlocked(blocks)
    return target


def cancel(
    current: TripStatus, *, leg_realised: bool, job_in_progress: bool, handled: bool
) -> TripStatus:
    """D50: only before execution. `job_in_progress` concerns a Job under way on this trip, the
    transfer legs at its start included (D17); `handled` is an event in force on the trip
    (`domain.handling.effective_events`)."""
    target = transition(current, TripStatus.CANCELLED)
    blocks = [
        block
        for block, found in (
            (CancellationBlock.LEG_REALISED, leg_realised),
            (CancellationBlock.JOB_IN_PROGRESS, job_in_progress),
            (CancellationBlock.HANDLED, handled),
        )
        if found
    ]
    if blocks:
        raise CancellationBlocked(blocks)
    return target
