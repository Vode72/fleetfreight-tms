"""Order state chain (R3, D50, D124, D131, D135). Pure domain module.

States (the values are stored; the database CHECK follows `OrderStatus`):

    draft ------------------\
    quote -> quoted ---------+--> open -> routed -> planned -> in_transit -> delivered -> invoiced
    received ---------------/
    quote, quoted, received --> rejected          open, routed, planned --> cancelled

- A draft is confirmed (-> open), the same transition as accepting a quote or a received order
  (D124, D131). A draft and a quote are deleted, not cancelled or rejected; a draft is no
  realised event, so the deletion does not break rule 9 (D131, D135). Everything else is
  cancelled under D50 or rejected, and never deleted.
- Cancelling is possible from open, routed and planned only, never from in_transit or later
  (D50); a cancellation needs a reason. Rejecting needs a reason too (D124); a rejected quote or
  received order never was an order.
- Return transitions follow the order's trips and are never a user's choice: routed -> open,
  planned -> routed, in_transit -> planned (a reversed pickup) and delivered -> in_transit (a
  reversed delivery, D151). They have their own function (`return_transition`), so that
  `can_transition(_, OPEN)` still means confirming. A credit note comes with invoicing.
- Confirming gives the order its code (`assigns_order_code`); only the states in
  `CODE_STATES` carry one.
- An expired quote (`quote_valid_until`) is only a warning (order_validation), never an
  automatic transition (rule 8).

A forbidden transition raises `ForbiddenTransition`, which the API turns into 409.
"""

from collections.abc import Sequence
from enum import StrEnum


class OrderStatus(StrEnum):
    DRAFT = "draft"
    QUOTE = "quote"
    QUOTED = "quoted"
    RECEIVED = "received"
    REJECTED = "rejected"
    OPEN = "open"
    ROUTED = "routed"
    PLANNED = "planned"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"
    INVOICED = "invoiced"
    CANCELLED = "cancelled"


class ForbiddenTransition(ValueError):
    """The state chain does not allow this transition (API: 409)."""

    def __init__(self, current: OrderStatus, target: OrderStatus) -> None:
        super().__init__(f"order cannot move from {current.value} to {target.value}")
        self.current = current
        self.target = target


class ReasonRequired(ValueError):
    """Cancelling and rejecting need a reason (D50, D124)."""

    def __init__(self, target: OrderStatus) -> None:
        super().__init__(f"moving to {target.value} needs a reason")
        self.target = target


class NotDeletable(ValueError):
    """Only a draft or a quote is deleted (D131, D135); the others are cancelled (API: 409)."""

    code = "not_deletable"

    def __init__(self, current: OrderStatus) -> None:
        super().__init__(f"an order in state {current.value} is not deleted: cancel or reject it")
        self.current = current


class NotEditable(ValueError):
    """The order's state does not allow these changes (D138; API: 409 with the allowed fields)."""

    code = "not_editable"

    def __init__(self, current: OrderStatus, fields: Sequence[str], allowed: frozenset[str]):
        super().__init__(
            f"an order in state {current.value} cannot change: {', '.join(sorted(fields))}"
        )
        self.current = current
        self.fields = tuple(sorted(fields))
        self.allowed = allowed


class DeletionBlock(StrEnum):
    """What still refers to a draft or a quote and so stops its deletion."""

    SPLIT_ORDERS = "split_orders"  # orders split from it (`split_from_order_id`, RESTRICT)
    HOLDS = "holds"  # holds on it (`holds.order_id`, RESTRICT; none can exist on a draft, D136)


class DeletionBlocked(ValueError):
    """A draft or a quote is deletable by state but something refers to it (API: 409)."""

    code = "deletion_blocked"

    def __init__(self, blocks: Sequence[DeletionBlock]) -> None:
        names = ", ".join(b.value for b in blocks)
        super().__init__(f"the order is still referred to by: {names}")
        self.blocks = tuple(blocks)


# States before an order is confirmed or rejected: no order code, not in planning, no capacity
# and no statistics (D124, D131).
PRE_ORDER_STATES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.DRAFT, OrderStatus.QUOTE, OrderStatus.QUOTED, OrderStatus.RECEIVED}
)

# States that never had a code: the pre-order states and a rejection (it never was an order).
# Everything else, a cancelled order included, has an order code (D130).
NO_CODE_STATES: frozenset[OrderStatus] = PRE_ORDER_STATES | {OrderStatus.REJECTED}
CODE_STATES: frozenset[OrderStatus] = frozenset(OrderStatus) - NO_CODE_STATES

# States an order is an order in the full sense: required fields are mandatory (from open on).
CONFIRMED_STATES: frozenset[OrderStatus] = CODE_STATES

TERMINAL_STATES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.REJECTED, OrderStatus.INVOICED, OrderStatus.CANCELLED}
)

# States in which a quote or a draft may be deleted (D131, D135).
DELETABLE_STATES: frozenset[OrderStatus] = frozenset({OrderStatus.DRAFT, OrderStatus.QUOTE})

_ALLOWED: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.DRAFT: frozenset({OrderStatus.OPEN}),
    OrderStatus.QUOTE: frozenset({OrderStatus.QUOTED, OrderStatus.OPEN, OrderStatus.REJECTED}),
    OrderStatus.QUOTED: frozenset({OrderStatus.OPEN, OrderStatus.REJECTED}),
    OrderStatus.RECEIVED: frozenset({OrderStatus.OPEN, OrderStatus.REJECTED}),
    OrderStatus.OPEN: frozenset({OrderStatus.ROUTED, OrderStatus.CANCELLED}),
    OrderStatus.ROUTED: frozenset({OrderStatus.PLANNED, OrderStatus.CANCELLED}),
    OrderStatus.PLANNED: frozenset({OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED}),
    OrderStatus.IN_TRANSIT: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset({OrderStatus.INVOICED}),
    OrderStatus.INVOICED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

# D151: one step back along the chain, when the order's trips or events change.
_RETURNS: dict[OrderStatus, OrderStatus] = {
    OrderStatus.ROUTED: OrderStatus.OPEN,
    OrderStatus.PLANNED: OrderStatus.ROUTED,
    OrderStatus.IN_TRANSIT: OrderStatus.PLANNED,
    OrderStatus.DELIVERED: OrderStatus.IN_TRANSIT,
}

_REASON_REQUIRED = frozenset({OrderStatus.CANCELLED, OrderStatus.REJECTED})


def allowed_targets(current: OrderStatus) -> frozenset[OrderStatus]:
    return _ALLOWED[current]


def can_transition(current: OrderStatus, target: OrderStatus) -> bool:
    return target in _ALLOWED[current]


def assigns_order_code(current: OrderStatus, target: OrderStatus) -> bool:
    """True when the transition gives the order its code (D130): the first move to a code state."""
    return current in NO_CODE_STATES and target in CODE_STATES


def transition(current: OrderStatus, target: OrderStatus, reason: str | None = None) -> OrderStatus:
    """Validate a transition and return the new state.

    Raises ForbiddenTransition (409) for a transition the chain does not have, and ReasonRequired
    when cancelling or rejecting without a reason (a blank one counts as none).
    """
    if not can_transition(current, target):
        raise ForbiddenTransition(current, target)
    if target in _REASON_REQUIRED and not (reason and reason.strip()):
        raise ReasonRequired(target)
    return target


def return_transition(current: OrderStatus, target: OrderStatus) -> OrderStatus:
    """Validate a step back that follows the order's trips (domain.order_progress)."""
    if _RETURNS.get(current) is not target:
        raise ForbiddenTransition(current, target)
    return target


def is_deletable(status: OrderStatus) -> bool:
    return status in DELETABLE_STATES


def ensure_deletable(status: OrderStatus, *, split_orders: int = 0, holds: int = 0) -> None:
    """Raise NotDeletable unless the order is a draft or a quote (D131, D135), and
    DeletionBlocked while orders split from it or holds on it exist (the counts)."""
    if not is_deletable(status):
        raise NotDeletable(status)
    blocks = [
        block
        for block, count in (
            (DeletionBlock.SPLIT_ORDERS, split_orders),
            (DeletionBlock.HOLDS, holds),
        )
        if count > 0
    ]
    if blocks:
        raise DeletionBlocked(blocks)


def is_in_planning(status: OrderStatus) -> bool:
    """Whether the order shows in planning and takes capacity: from open until it is delivered.

    Draft, quote, quoted and received orders do not (D124, D131); a rejected, cancelled,
    delivered or invoiced order no longer needs planning.
    """
    return status in {
        OrderStatus.OPEN,
        OrderStatus.ROUTED,
        OrderStatus.PLANNED,
        OrderStatus.IN_TRANSIT,
    }


def counts_in_statistics(status: OrderStatus) -> bool:
    """Fill-rate and load type statistics skip the pre-order states and rejected orders (D124)."""
    return status not in NO_CODE_STATES


# --- editing (D138) ---------------------------------------------------------------------------

# Until the goods are delivered the whole order may change: the delivery window may change on a
# running transport too (D82), and 2C-2 narrows `in_transit` together with the correction mode
# of the trip (D97). The references stay editable in every one of these states.
FULLY_EDITABLE_STATES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.DRAFT,
        OrderStatus.QUOTE,
        OrderStatus.QUOTED,
        OrderStatus.RECEIVED,
        OrderStatus.OPEN,
        OrderStatus.ROUTED,
        OrderStatus.PLANNED,
        OrderStatus.IN_TRANSIT,
    }
)

# A delivered order waits for invoicing: its references and notes may still change, and so may
# what the invoice is based on and is often corrected only after delivery (D138): the payer, and
# the weight and declared LDM of the existing lines (`lines.<field>`; adding, removing or
# reordering lines counts as `lines` and is refused). Every change is in the audit log. The
# delivered quantity is no order field: it comes from the events and the POD (rule 9). These
# changes lock also when the trip is financially closed (D132), which 2C-3 adds.
DELIVERED_LINE_FIELDS: frozenset[str] = frozenset({"weight_kg", "declared_ldm"})
DELIVERED_EDITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "customer_reference",
        "po_number",
        "pickup_reference",
        "delivery_reference",
        "note_internal",
        "note_carrier",
        "note_freight_exchange",
        "payer_customer_id",
        "payer_source",
        *(f"lines.{name}" for name in DELIVERED_LINE_FIELDS),
    }
)

# Marker for "every field" in `editable_fields`.
ALL_FIELDS = "*"

# D141: a confirmed order's department changes only by moving the order (`domain.departments`),
# never by an ordinary save, although the state lets every other field change.
DEPARTMENT_FIELD = "department_id"


def editable_fields(status: OrderStatus) -> frozenset[str]:
    """The fields that may change in this state: `{ALL_FIELDS}`, a list, or none (invoiced,
    cancelled and rejected orders are closed)."""
    if status in FULLY_EDITABLE_STATES:
        return frozenset({ALL_FIELDS})
    if status is OrderStatus.DELIVERED:
        return DELIVERED_EDITABLE_FIELDS
    return frozenset()


def is_editable(status: OrderStatus) -> bool:
    return bool(editable_fields(status))


def ensure_editable(status: OrderStatus, changed: Sequence[str]) -> None:
    """Raise NotEditable when the state does not allow a change of one of the `changed` fields.

    An attempt to save a closed order raises even without changes, so a stale form learns that
    the order is closed. The dangerous goods and temperature count as the fields
    `dangerous_goods` and `temperature`; a change of a value on the same lines counts as
    `lines.<field>`, any other change of the lines (added, removed, reordered) as `lines`.
    A confirmed order's department is refused in every state (D141).
    """
    allowed = editable_fields(status)
    if DEPARTMENT_FIELD in changed and status in CONFIRMED_STATES:
        raise NotEditable(status, [DEPARTMENT_FIELD], allowed)
    if ALL_FIELDS in allowed:
        return
    refused = [name for name in changed if name not in allowed]
    if refused or not allowed:
        raise NotEditable(status, refused, allowed)
