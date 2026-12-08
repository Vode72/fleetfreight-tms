"""Holds (D117, D125, D130). Pure domain module.

A hold is a person's or an external event's decision that stops planning, execution or invoicing
until someone releases it with a reason. It is not recalculated like a Plan Check result, so it
is a stored row (`holds`). A hold is never deleted or edited, only released, and the system may
set a hold (e.g. a credit limit) but never releases one (rule 8).

2C-1 has the targets customer, carrier and order; trip and job come in 2C-2 and invoice in 2C-3.

Inheritance is computed, never copied into rows: a customer's hold applies to all orders where
the customer is the orderer or the freight payer, and an order's own hold applies to the order.
A carrier's hold ("do not use", D125) does not reach orders: it stops linking the carrier to a
leg or a Job (2C-2). An order's own hold cannot be set on a draft or a quote (D133): they are
always deletable, and a customer's hold shows on them as an inherited one. The database
refuses it too (a trigger on `holds`). A hold does not stop confirming an order; an active customer or order hold
is a warning at confirmation and a planning hold stops planning (409 `hold_planning`, D117).
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from domain.order_states import OrderStatus

# States in which an order's own hold cannot be set (D133).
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
    """Raise HoldNotAllowed for a draft or a quote (D133)."""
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


@dataclass(frozen=True)
class Hold:
    """The part of a `holds` row the rules read. Exactly one target is set (2C-1: three)."""

    id: uuid.UUID
    hold_type: HoldType
    category: HoldCategory
    reason: str
    customer_id: uuid.UUID | None = None
    carrier_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    released_at: datetime | None = None

    def __post_init__(self) -> None:
        targets = [t for t in (self.customer_id, self.carrier_id, self.order_id) if t is not None]
        if len(targets) != 1:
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
) -> list[EffectiveHold]:
    """The active holds that apply to an order, with where each comes from.

    An order's own hold, the orderer's holds and the payer's holds (when the payer is another
    customer). A customer that is both orderer and payer is reported once, as orderer. Released
    holds and holds on carriers are left out.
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
    return result


def blocking(effective: Sequence[EffectiveHold], hold_type: HoldType) -> list[EffectiveHold]:
    """The effective holds that stop the given kind of work: planning, execution or invoicing."""
    return [e for e in effective if e.hold.hold_type is hold_type]
