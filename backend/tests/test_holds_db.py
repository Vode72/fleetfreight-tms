"""Holds (D117, D125): constraints and the immutability trigger against the migrated schema."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from db.models import User
from tests.test_orders_db import _order, _refused, _scalar, _violates
from tests.test_registers_db import _carrier, _customer, _insert, _location

pytestmark = pytest.mark.usefixtures("clean_registers")


@pytest.fixture
def user(add_user: Callable[..., User]) -> uuid.UUID:
    return add_user(email=f"holds-{uuid.uuid4()}@demo.example.com").id


@pytest.fixture
def customer(test_engine: Engine) -> uuid.UUID:
    return _customer(test_engine)


def _hold(engine: Engine, user_id: uuid.UUID | None, **kw: Any) -> uuid.UUID:
    values: dict[str, Any] = {
        "hold_type": "planning",
        "category": "credit",
        "reason": "Demo: credit limit exceeded",
        "source": "manual",
        "created_by": user_id,
    }
    values |= kw
    return _insert(engine, "holds", **values)


def _update(engine: Engine, hold_id: uuid.UUID, sql: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE holds SET {sql} WHERE id = :id"), {"id": hold_id, **params})


@pytest.fixture
def open_order(test_engine: Engine, customer: uuid.UUID) -> uuid.UUID:
    """A confirmed order: an order's own hold needs one (D136)."""
    return _order(test_engine, customer, _location(test_engine), base="open")


def test_a_hold_has_exactly_one_target(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID, open_order: uuid.UUID
) -> None:
    order = open_order
    carrier = _carrier(test_engine)
    _hold(test_engine, user, customer_id=customer)
    _hold(test_engine, user, order_id=order)
    _hold(test_engine, user, carrier_id=carrier, category="insurance")  # D125
    # a draft trip too: a planning hold stops it from being planned
    trip = _insert(test_engine, "trips", status="draft")
    job = _insert(test_engine, "jobs", status="open")
    _hold(test_engine, user, trip_id=trip)
    _hold(test_engine, user, job_id=job)
    _violates("ck_holds_one_target", _hold, test_engine, user, trip_id=trip, job_id=job)
    _refused(test_engine, "holds", "DELETE FROM trips WHERE id = :i", i=trip)
    _violates("ck_holds_one_target", _hold, test_engine, user)
    _violates("ck_holds_one_target", _hold, test_engine, user, customer_id=customer, order_id=order)
    _violates(
        "ck_holds_one_target",
        _hold,
        test_engine,
        user,
        customer_id=customer,
        carrier_id=carrier,
        order_id=order,
    )


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("ck_holds_hold_type", {"hold_type": "stop"}),
        ("ck_holds_category", {"category": "weather"}),
        ("ck_holds_source", {"source": "magic"}),
        ("ck_holds_reason_not_blank", {"reason": "  "}),
        ("ck_holds_release_complete", {"released_at": datetime(2026, 12, 8, tzinfo=UTC)}),
        ("ck_holds_release_reason_not_blank", {"release_reason": "  "}),
    ],
)
def test_hold_rejections(
    test_engine: Engine,
    user: uuid.UUID,
    customer: uuid.UUID,
    constraint: str,
    changes: dict[str, Any],
) -> None:
    if constraint == "ck_holds_release_reason_not_blank":
        changes = {**changes, "released_at": datetime(2026, 12, 8, tzinfo=UTC), "released_by": user}
    _violates(constraint, _hold, test_engine, user, customer_id=customer, **changes)


def test_every_category_type_and_source_is_accepted(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID
) -> None:
    for category in (
        "customs",
        "credit",
        "documents",
        "damage",
        "compliance",
        "customer_request",
        "insurance",
        "other",
    ):
        _hold(test_engine, user, customer_id=customer, category=category)
    for hold_type in ("planning", "execution", "invoicing"):
        _hold(test_engine, user, customer_id=customer, hold_type=hold_type)
    # a system hold or one from an event needs no person; a hand-made one does
    _hold(test_engine, None, customer_id=customer, source="system", source_ref=uuid.uuid4())
    _hold(test_engine, None, customer_id=customer, source="customs_event")
    _hold(test_engine, None, customer_id=customer, source="deviation")
    _violates("ck_holds_manual_creator", _hold, test_engine, None, customer_id=customer)


def test_a_hold_is_released_once_with_person_time_and_reason(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID
) -> None:
    hold = _hold(test_engine, user, customer_id=customer)
    _violates(
        "ck_holds_release_complete",
        _update,
        test_engine,
        hold,
        "released_at = now()",
    )
    _update(
        test_engine,
        hold,
        "released_at = now(), released_by = :u, release_reason = 'Demo: paid'",
        u=user,
    )
    assert _scalar(test_engine, "SELECT released_at FROM holds WHERE id = :i", i=hold) is not None


def test_an_active_hold_changes_only_its_release_and_comment(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID
) -> None:
    hold = _hold(test_engine, user, customer_id=customer)
    _update(test_engine, hold, "comment = 'Demo: waiting for the customer'")
    for change in (
        "reason = 'rewritten'",
        "hold_type = 'invoicing'",
        "category = 'other'",
        "source = 'system'",
        "created_by = NULL, source = 'system'",
        "created_at = now() - interval '1 day'",
    ):
        with pytest.raises(IntegrityError, match="only the release and the comment"):
            _update(test_engine, hold, change)
    other = _customer(test_engine, "Demo Other Oy")
    with pytest.raises(IntegrityError, match="only the release and the comment"):
        _update(test_engine, hold, "customer_id = :c", c=other)


def test_a_released_hold_is_frozen(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID
) -> None:
    hold = _hold(test_engine, user, customer_id=customer)
    _update(
        test_engine,
        hold,
        "released_at = now(), released_by = :u, release_reason = 'Demo: paid'",
        u=user,
    )
    for change in (
        "comment = 'late note'",
        "release_reason = 'rewritten'",
        "released_at = NULL, released_by = NULL, release_reason = NULL",  # no re-opening
    ):
        with pytest.raises(IntegrityError, match="released hold cannot be changed"):
            _update(test_engine, hold, change)


def test_a_hold_is_never_deleted(test_engine: Engine, user: uuid.UUID, customer: uuid.UUID) -> None:
    active = _hold(test_engine, user, customer_id=customer)
    released = _hold(test_engine, user, customer_id=customer)
    _update(
        test_engine,
        released,
        "released_at = now(), released_by = :u, release_reason = 'Demo'",
        u=user,
    )
    for hold in (active, released):
        _refused(test_engine, "released, not deleted", "DELETE FROM holds WHERE id = :i", i=hold)
    assert _scalar(test_engine, "SELECT count(*) FROM holds") == 2


@pytest.mark.parametrize("status", ["draft", "quote"])
def test_an_order_hold_cannot_be_set_on_a_draft_or_a_quote(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID, status: str
) -> None:
    """D136: a draft or a quote is always deletable, so it cannot be held."""
    order = _order(test_engine, customer, status=status)
    with pytest.raises(IntegrityError, match="a hold cannot be set on order"):
        _hold(test_engine, user, order_id=order)
    # the customer's hold is no order hold: it may exist and shows on the order as inherited
    _hold(test_engine, user, customer_id=customer)
    assert _scalar(test_engine, "SELECT count(*) FROM holds") == 1


@pytest.mark.parametrize(
    "status", ["quoted", "received", "open", "routed", "planned", "in_transit", "delivered"]
)
def test_an_order_hold_can_be_set_on_the_other_states(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID, status: str
) -> None:
    place = _location(test_engine)
    if status in ("quoted", "received"):
        order = _order(test_engine, customer, status=status)
    else:
        order = _order(test_engine, customer, place, base="open", status=status)
    _hold(test_engine, user, order_id=order)


def test_targets_with_holds_are_kept(
    test_engine: Engine, user: uuid.UUID, customer: uuid.UUID, open_order: uuid.UUID
) -> None:
    order = open_order
    _hold(test_engine, user, order_id=order)
    _hold(test_engine, user, customer_id=customer)
    # an open order is never deleted (the state trigger comes before the foreign key)
    with pytest.raises(IntegrityError, match="is not deleted"), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order})
    held = _customer(test_engine, "Demo Held Oy")
    _hold(test_engine, user, customer_id=held)
    with pytest.raises(IntegrityError, match="fk_holds_customer_id"), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM customers WHERE id = :i"), {"i": held})
