"""The department of an order (D141). Pure domain module.

Departments are a maintained list (`departments`). An order has one; a draft may lack it, the
confirmation requires it (`order_validation`). It is a choice and a filter, never a limit on who
sees what (D126 stays), and it is no equipment or temperature requirement.

Until the confirmation the department is suggested: the orderer's default department, else the
user's own. `department_source` tells which one the stored department follows, or that it was
chosen by hand (`manual`): a suggested one is suggested again when the orderer changes, a
manual one stays. From the confirmation on it changes only by moving the order
(`move_department`), with a reason that goes to the change log (D129). An order confirmed
before D141 has none: its first department needs no reason, as nothing is changed.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from domain.order_states import (
    CONFIRMED_STATES,
    DEPARTMENT_FIELD,
    NotEditable,
    OrderStatus,
    editable_fields,
)


class DepartmentSource(StrEnum):
    """What the stored department follows, or that it was chosen by hand."""

    CUSTOMER = "customer"
    USER = "user"
    MANUAL = "manual"


class DepartmentReasonRequired(ValueError):
    """Moving an order from one department to another needs a reason (API: 422)."""


class DepartmentUnchanged(ValueError):
    """The order is already in the department (API: 422)."""

    code = "department_unchanged"


@dataclass(frozen=True)
class DepartmentChoice:
    department_id: uuid.UUID | None = None
    source: DepartmentSource | None = None


def suggest_department(
    customer_default: uuid.UUID | None, user_department: uuid.UUID | None
) -> DepartmentChoice:
    """The orderer's default department, else the user's own, else none. Pass active
    departments only: an archived one is not chosen anew (D72)."""
    if customer_default is not None:
        return DepartmentChoice(customer_default, DepartmentSource.CUSTOMER)
    if user_department is not None:
        return DepartmentChoice(user_department, DepartmentSource.USER)
    return DepartmentChoice()


def can_move_department(status: OrderStatus) -> bool:
    """A confirmed order until it is invoiced or cancelled; before the confirmation the
    department is an ordinary field."""
    return status in CONFIRMED_STATES and bool(editable_fields(status))


def move_reason_required(current: uuid.UUID | None) -> bool:
    """A change needs a reason; the first department of a confirmed order does not (D141)."""
    return current is not None


def move_department(
    status: OrderStatus,
    current: uuid.UUID | None,
    target: uuid.UUID,
    reason: str | None,
) -> str | None:
    """Check a move and return the reason to log, trimmed (None when none was given).

    Raises NotEditable (409), DepartmentUnchanged and DepartmentReasonRequired (422).
    """
    if not can_move_department(status):
        raise NotEditable(status, [DEPARTMENT_FIELD], editable_fields(status))
    if target == current:
        raise DepartmentUnchanged("the order is already in this department")
    trimmed = (reason or "").strip() or None
    if move_reason_required(current) and trimmed is None:
        raise DepartmentReasonRequired("moving to another department needs a reason")
    return trimmed
