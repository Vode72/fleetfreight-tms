import uuid

import pytest

from domain.departments import (
    DepartmentChoice,
    DepartmentReasonRequired,
    DepartmentSource,
    DepartmentUnchanged,
    can_move_department,
    move_department,
    suggest_department,
)
from domain.order_states import NotEditable, OrderStatus, ensure_editable

A, B = uuid.uuid4(), uuid.uuid4()
MOVABLE = {
    OrderStatus.OPEN,
    OrderStatus.ROUTED,
    OrderStatus.PLANNED,
    OrderStatus.IN_TRANSIT,
    OrderStatus.DELIVERED,
}


def test_the_orderers_default_comes_before_the_users_own() -> None:
    assert suggest_department(A, B) == DepartmentChoice(A, DepartmentSource.CUSTOMER)
    assert suggest_department(None, B) == DepartmentChoice(B, DepartmentSource.USER)
    assert suggest_department(None, None) == DepartmentChoice(None, None)


@pytest.mark.parametrize("status", list(OrderStatus))
def test_a_department_is_moved_from_confirmation_to_delivery(status: OrderStatus) -> None:
    assert can_move_department(status) is (status in MOVABLE)
    if status in MOVABLE:
        assert move_department(status, A, B, " Demo reason ") == "Demo reason"
    else:
        with pytest.raises(NotEditable):
            move_department(status, A, B, "Demo")


@pytest.mark.parametrize("reason", [None, "", "  "])
def test_a_change_needs_a_reason_and_the_first_department_does_not(reason: str | None) -> None:
    with pytest.raises(DepartmentReasonRequired):
        move_department(OrderStatus.OPEN, A, B, reason)
    assert move_department(OrderStatus.OPEN, None, B, reason) is None
    assert move_department(OrderStatus.OPEN, None, B, "Demo") == "Demo"


def test_moving_to_the_same_department_is_refused() -> None:
    with pytest.raises(DepartmentUnchanged):
        move_department(OrderStatus.OPEN, A, A, "Demo")


def test_an_ordinary_save_changes_the_department_only_before_the_confirmation() -> None:
    ensure_editable(OrderStatus.DRAFT, ["department_id"])
    ensure_editable(OrderStatus.QUOTE, ["department_id"])
    ensure_editable(OrderStatus.OPEN, ["note_internal"])
    for status in MOVABLE:
        with pytest.raises(NotEditable) as refused:
            ensure_editable(status, ["department_id", "note_internal"])
        assert refused.value.fields == ("department_id",)
