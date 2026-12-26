"""Holds (D117, D125, D130). Pure domain module.

A hold is a person's or an external event's decision that stops planning, execution or invoicing
until someone releases it with a reason. It is not recalculated like a Plan Check result, so it
is a stored row (`holds`). A hold is never deleted or edited, only released, and the system may
set a hold (e.g. a credit limit) but never releases one (rule 8).

The targets are customer, carrier, order, trip and Job; the invoice comes in 2C-3.

Inheritance is computed, never copied into rows: a customer's hold applies to all orders where
the customer is the orderer or the freight payer, and an order's own hold applies to the order.
A trip's hold applies to all its orders, and the holds of the orders and Jobs show on the trip;
a Job stops for its own, its carrier's and its trips' holds. A carrier's hold ("do not use", D125)
does not reach orders: it stops linking the carrier to a Job. An order's own hold cannot be set on
a draft or a quote (D136): they are always deletable, and a customer's hold shows on them as an
inherited one. The database refuses it too (a trigger on `holds`). A draft trip can be held, since
a planning hold stops draft -> planned; it is then not deletable. A hold does not stop confirming
an order; an active customer or order hold is a warning at confirmation and a planning hold stops
planning (409 `hold_planning`, D117).
"""

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from domain.order_states import OrderStatus
from domain.roles import Role

# States in which an order's own hold cannot be set (D136).
STATES_WITHOUT_ORDER_HOLD: frozenset[OrderStatus] = frozenset(
    {OrderStatus.DRAFT, OrderStatus.QUOTE}
)


class HoldNotAllowed(ValueError):
    """An order's own hold cannot be set in this state (API: 409)."""

    code = "hold_not_allowed"

    def __init__(self, status: OrderStatus) -> None:
        super().__init__(f"an order in state {status.value} cannot be held")
        self.status = status


def can_hold_order(status: OrderStatus) -> bool:
    return status not in STATES_WITHOUT_ORDER_HOLD


def ensure_order_can_be_held(status: OrderStatus) -> None:
    """Raise HoldNotAllowed for a draft or a quote (D136)."""
    if not can_hold_order(status):
        raise HoldNotAllowed(status)


class HoldType(StrEnum):
    PLANNING = "planning"
    EXECUTION = "execution"
    INVOICING = "invoicing"


class HoldCategory(StrEnum):
    CUSTOMS = "customs"
    CREDIT = "credit"
    DOCUMENTS = "documents"
    DAMAGE = "damage"
    COMPLIANCE = "compliance"
    CUSTOMER_REQUEST = "customer_request"
    INSURANCE = "insurance"
    OTHER = "other"


class HoldSource(StrEnum):
    MANUAL = "manual"
    CUSTOMS_EVENT = "customs_event"
    DEVIATION = "deviation"
    SYSTEM = "system"


class HoldOrigin(StrEnum):
    """Where an order's effective hold comes from."""

    ORDER = "order"
    CUSTOMER_AS_ORDERER = "customer_as_orderer"
    CUSTOMER_AS_PAYER = "customer_as_payer"
    TRIP = "trip"


@dataclass(frozen=True)
class Hold:
    """The part of a `holds` row the rules read. Exactly one target is set."""

    id: uuid.UUID
    hold_type: HoldType
    category: HoldCategory
    reason: str
    customer_id: uuid.UUID | None = None
    carrier_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    trip_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    released_at: datetime | None = None

    def __post_init__(self) -> None:
        targets = (self.customer_id, self.carrier_id, self.order_id, self.trip_id, self.job_id)
        if sum(t is not None for t in targets) != 1:
            raise ValueError("a hold has exactly one target")

    @property
    def is_active(self) -> bool:
        return self.released_at is None


@dataclass(frozen=True)
class EffectiveHold:
    hold: Hold
    origin: HoldOrigin


def validate_reason(reason: str, what: str = "reason") -> str:
    """A hold's reason and its release reason are required and stored trimmed."""
    stripped = reason.strip()
    if not stripped:
        raise ValueError(f"{what} must not be empty")
    return stripped


def effective_holds_for_order(
    order_id: uuid.UUID,
    orderer_id: uuid.UUID,
    payer_id: uuid.UUID | None,
    holds: Iterable[Hold],
    trip_ids: Collection[uuid.UUID] = (),
) -> list[EffectiveHold]:
    """The active holds that apply to an order, with where each comes from.

    An order's own hold, the orderer's holds and the payer's holds (when the payer is another
    customer), and the holds of the trips it is on (`trip_ids`, without the cancelled ones). A
    customer that is both orderer and payer is reported once, as orderer. Released holds and holds
    on carriers and Jobs are left out.
    """
    result: list[EffectiveHold] = []
    for hold in holds:
        if not hold.is_active:
            continue
        if hold.order_id == order_id:
            result.append(EffectiveHold(hold, HoldOrigin.ORDER))
        elif hold.customer_id is not None and hold.customer_id == orderer_id:
            result.append(EffectiveHold(hold, HoldOrigin.CUSTOMER_AS_ORDERER))
        elif hold.customer_id is not None and hold.customer_id == payer_id:
            result.append(EffectiveHold(hold, HoldOrigin.CUSTOMER_AS_PAYER))
        elif hold.trip_id is not None and hold.trip_id in trip_ids:
            result.append(EffectiveHold(hold, HoldOrigin.TRIP))
    return result


def blocking(effective: Sequence[EffectiveHold], hold_type: HoldType) -> list[EffectiveHold]:
    """The effective holds that stop the given kind of work: planning, execution or invoicing."""
    return [e for e in effective if e.hold.hold_type is hold_type]


# --- Trips and Jobs (2C-2a-2) -----------------------------------------------------------------


def _unique(holds: Iterable[Hold]) -> list[Hold]:
    """Each hold once: one customer's hold may come through several orders of a trip."""
    return list({hold.id: hold for hold in holds if hold.is_active}.values())


def holds_of_trip(
    trip_id: uuid.UUID,
    order_holds: Mapping[uuid.UUID, Sequence[EffectiveHold]],
    holds: Iterable[Hold],
) -> list[Hold]:
    """The active holds of the trip itself and of its orders (inherited ones included,
    `effective_holds_for_order`). They stop planning the trip and stop its Jobs.

    An order may be on several trips (D14): the hold of another trip does not stop this one.
    """
    own = [hold for hold in holds if hold.trip_id == trip_id]
    inherited = [
        effective.hold
        for found in order_holds.values()
        for effective in found
        if effective.origin is not HoldOrigin.TRIP
    ]
    return _unique([*own, *inherited])


def holds_on_trip(
    trip_holds: Iterable[Hold],
    jobs: Mapping[uuid.UUID, uuid.UUID | None],
    holds: Iterable[Hold],
) -> list[Hold]:
    """All active holds that show on a trip: `holds_of_trip` and those of its Jobs and their
    carriers (`jobs`: Job -> carrier). The hold tells its own target, so no origin is given.

    An execution hold here stops confirming the trip. Planning is checked with `holds_of_trip`:
    a carrier's planning hold stops linking it, and work already agreed shows as RISK (D125).
    """
    carriers = {carrier for carrier in jobs.values() if carrier is not None}
    of_jobs = [
        hold
        for hold in holds
        if (hold.job_id is not None and hold.job_id in jobs)
        or (hold.carrier_id is not None and hold.carrier_id in carriers)
    ]
    return _unique([*trip_holds, *of_jobs])


def holds_on_job(
    job_id: uuid.UUID,
    carrier_id: uuid.UUID | None,
    trip_holds: Iterable[Hold],
    holds: Iterable[Hold],
) -> list[Hold]:
    """The active holds that stop a Job: its own, its carrier's, and those of the trips it drives
    (`trip_holds` from `holds_of_trip`, so another Job of the trip does not stop this one)."""
    own = [
        hold
        for hold in holds
        if hold.job_id == job_id or (carrier_id is not None and hold.carrier_id == carrier_id)
    ]
    return _unique([*own, *trip_holds])


class HeldError(ValueError):
    """An active hold stops the work (API: 409 with this code, D117)."""

    def __init__(self, hold_type: HoldType, holds: Sequence[Hold]) -> None:
        super().__init__(f"{hold_type.value} is on hold")
        self.code = f"hold_{hold_type.value}"
        self.hold_type = hold_type
        self.holds = tuple(holds)


def ensure_not_held(holds: Iterable[Hold], hold_type: HoldType) -> None:
    """Planning: linking an order or a carrier, and draft -> planned. Execution: confirming the
    trip or a Job and sending it to the driver. Invoicing: making invoice lines (phase 6)."""
    found = [h for h in holds if h.is_active and h.hold_type is hold_type]
    if found:
        raise HeldError(hold_type, found)


def may_set(role: Role) -> bool:
    return role in (Role.ADMIN, Role.PLANNER)


def may_release(role: Role, hold: Hold) -> bool:
    """A planner releases planning and execution holds; invoicing holds and credit holds need an
    admin. The system never releases (rule 8)."""
    if hold.hold_type is HoldType.INVOICING or hold.category is HoldCategory.CREDIT:
        return role is Role.ADMIN
    return may_set(role)
