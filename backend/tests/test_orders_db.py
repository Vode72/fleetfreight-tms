"""Constraints, triggers and services of the 2C-1a order tables against the migrated schema."""

import threading
import uuid
from collections.abc import Callable
from datetime import date, time
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from db.audit_log import write_audit
from db.models import AuditLog, Order
from db.order_codes import allocate_order_code
from db.orders import column_values, delete_order
from domain.audit import (
    AuditEntityType,
    create_entry,
    delete_entry,
    new_request_id,
    update_entries,
)
from domain.order_states import DeletionBlock, DeletionBlocked, NotDeletable
from domain.order_validation import FindingCode
from tests.test_registers_db import _customer, _insert, _location

pytestmark = pytest.mark.usefixtures("clean_registers")

CONFIRMED = {
    "status": "open",
    "load_type": "PTL",
    "order_code": "FF-000001",
    "confirmed_at": "2026-12-08T10:00:00+00:00",
    "confirmed_snapshot": "{}",
    "pickup_earliest_date": date(2026, 12, 11),
    "pickup_latest_date": date(2026, 12, 11),
    "delivery_earliest_date": date(2026, 12, 13),
    "delivery_latest_date": date(2026, 12, 13),
    "delivery_latest_time": time(14),
    "delivery_time_type": "TERMIN",
}

_codes = iter(range(1000, 10**6))


@pytest.fixture
def customer(test_engine: Engine) -> uuid.UUID:
    return _customer(test_engine)


@pytest.fixture
def place(test_engine: Engine) -> uuid.UUID:
    return _location(test_engine)


def _order(
    engine: Engine, customer_id: uuid.UUID, place_id: uuid.UUID | None = None, /, **kw: Any
) -> uuid.UUID:
    """A draft by default; `kw["base"] = "open"` starts from a valid confirmed order."""
    values: dict[str, Any] = {"customer_id": customer_id}
    if kw.pop("base", "draft") == "open":
        values |= CONFIRMED | {
            "order_code": f"FF-{next(_codes):06d}",
            "pickup_location_id": place_id,
            "delivery_location_id": place_id,
        }
    values |= kw
    values = {k: v for k, v in values.items() if v is not NOT_SET}
    return _insert(engine, "orders", **values)


NOT_SET = object()


def _violates(constraint: str, fn: Callable[..., Any], *args: Any, **kw: Any) -> None:
    """The statement is refused by exactly this named constraint."""
    with pytest.raises(IntegrityError) as error:
        fn(*args, **kw)
    assert error.value.orig.diag.constraint_name == constraint  # type: ignore[union-attr]


def _refused(engine: Engine, match: str, sql: str, **params: Any) -> None:
    """The statement runs in its own transaction and is refused with a message matching `match`."""
    with pytest.raises(IntegrityError, match=match), engine.begin() as conn:
        conn.execute(text(sql), params)


def _scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


# --- orders: a draft may be incomplete, a confirmed order may not


def test_a_draft_needs_only_the_customer(test_engine: Engine, customer: uuid.UUID) -> None:
    order = _order(test_engine, customer)
    with test_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT status, order_type, source, payer_source, order_code, load_type,"
                " pickup_tail_lift, delivery_tail_lift, delivery_notice_required,"
                " xl_certified, coil_well, tir_cable, top_loading, customs_required,"
                " pickup_instruction_visibility, created_at, updated_at FROM orders WHERE id = :i"
            ),
            {"i": order},
        ).one()
    assert (row.status, row.order_type, row.source, row.payer_source) == (
        "draft",
        "goods",
        "manual",
        "order_rule",
    )
    assert row.order_code is None and row.load_type is None
    assert not any([row.pickup_tail_lift, row.delivery_tail_lift, row.delivery_notice_required])
    assert not any([row.xl_certified, row.coil_well, row.tir_cable, row.top_loading])
    assert row.customs_required is False and row.pickup_instruction_visibility == "print"
    assert row.created_at.tzinfo is not None and row.updated_at.tzinfo is not None


def test_a_confirmed_order_is_accepted(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _order(test_engine, customer, place, base="open")


def test_cancelled_orders_keep_their_code_and_need_a_reason(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _order(test_engine, customer, place, base="open", status="cancelled", cancel_reason="Demo")
    _violates(
        "ck_orders_cancel_reason",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        status="cancelled",
    )


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("ck_orders_status", {"status": "bogus", "order_code": "FF-000099"}),
        ("ck_orders_order_type", {"order_type": "bogus"}),
        ("ck_orders_load_type", {"load_type": "XTL"}),
        ("ck_orders_source", {"source": "fax"}),
        ("ck_orders_incoterm_code", {"incoterm_code": "ABC"}),
        ("ck_orders_incoterm_version", {"incoterm_version": "2010"}),
        ("ck_orders_incoterm_place", {"incoterm_place": "Hamburg"}),
        ("ck_orders_incoterm_place", {"incoterm_code": "DAP", "incoterm_place": " "}),
        ("ck_orders_goods_category", {"goods_category": "weapons"}),
        ("ck_orders_high_value_category", {"high_value_category": "gold"}),
        ("ck_orders_payer_source", {"payer_source": "guess"}),
        ("ck_orders_pickup_instruction_visibility", {"pickup_instruction_visibility": "all"}),
        ("ck_orders_delivery_instruction_visibility", {"delivery_instruction_visibility": "all"}),
        ("ck_orders_delivery_time_type", {"delivery_time_type": "ASAP"}),
        ("ck_orders_load_type_goods", {"order_type": "washing", "load_type": "FTL"}),
        ("ck_orders_customer_reference_not_blank", {"customer_reference": "  "}),
        ("ck_orders_po_number_not_blank", {"po_number": ""}),
        ("ck_orders_pickup_reference_not_blank", {"pickup_reference": " "}),
        ("ck_orders_delivery_reference_not_blank", {"delivery_reference": ""}),
        ("ck_orders_min_internal_height_m", {"min_internal_height_m": 0}),
    ],
)
def test_draft_values_are_rejected_by_their_check(
    test_engine: Engine, customer: uuid.UUID, constraint: str, changes: dict[str, Any]
) -> None:
    _violates(constraint, _order, test_engine, customer, **changes)


# order code: NULL exactly in draft, quote, quoted, received and rejected (D130)


@pytest.mark.parametrize("status", ["draft", "quote", "quoted", "received"])
def test_pre_order_states_have_no_code(
    test_engine: Engine, customer: uuid.UUID, status: str
) -> None:
    _order(test_engine, customer, status=status)
    _violates(
        "ck_orders_order_code_state",
        _order,
        test_engine,
        customer,
        status=status,
        order_code="FF-000001",
    )


def test_a_rejected_order_has_no_code_but_a_reason(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    _order(test_engine, customer, status="rejected", reject_reason="Demo: too expensive")
    _violates(
        "ck_orders_order_code_state",
        _order,
        test_engine,
        customer,
        status="rejected",
        reject_reason="Demo",
        order_code="FF-000001",
    )
    _violates("ck_orders_reject_reason", _order, test_engine, customer, status="rejected")


@pytest.mark.parametrize(
    "status", ["open", "routed", "planned", "in_transit", "delivered", "invoiced", "cancelled"]
)
def test_order_states_need_a_code(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, status: str
) -> None:
    extra = {"cancel_reason": "Demo"} if status == "cancelled" else {}
    _order(test_engine, customer, place, base="open", status=status, **extra)
    _violates(
        "ck_orders_order_code_state",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        status=status,
        order_code=None,
        **extra,
    )


@pytest.mark.parametrize(
    "code", ["FF-12345", "ff-123456", "FF123456", "XX-123456", "FF-12345a", ""]
)
def test_order_code_format(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, code: str
) -> None:
    _violates(
        "ck_orders_order_code_format",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        order_code=code,
    )


def test_order_code_may_grow_and_must_be_unique(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _order(test_engine, customer, place, base="open", order_code="FF-1234567")
    _violates(
        "uq_orders_order_code",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        order_code="FF-1234567",
    )


# required from open on


def test_goods_orders_need_a_load_type_from_open_on(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _violates(
        "ck_orders_load_type_required",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        load_type=None,
    )
    # a wash order has none, and a draft goods order may lack it
    _order(test_engine, customer, place, base="open", order_type="washing", load_type=None)
    _order(test_engine, customer, order_type="goods")


@pytest.mark.parametrize(
    "changes",
    [
        {"pickup_location_id": None},
        {"pickup_earliest_date": None},
        {"pickup_latest_date": None},
    ],
)
def test_confirmed_pickup_is_required(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, changes: dict[str, Any]
) -> None:
    _violates(
        "ck_orders_confirmed_pickup", _order, test_engine, customer, place, base="open", **changes
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"delivery_location_id": None},
        {"delivery_earliest_date": None},
        {"delivery_latest_date": None},
        {"delivery_time_type": None},
    ],
)
def test_confirmed_delivery_is_required(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, changes: dict[str, Any]
) -> None:
    _violates(
        "ck_orders_confirmed_delivery", _order, test_engine, customer, place, base="open", **changes
    )


def test_confirmation_time_and_snapshot_follow_the_state(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _violates(
        "ck_orders_confirmed_at_state",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        confirmed_at=None,
        confirmed_snapshot=None,
    )
    _violates(
        "ck_orders_confirmed_at_state",
        _order,
        test_engine,
        customer,
        confirmed_at="2026-12-08T10:00:00+00:00",
        confirmed_snapshot="{}",
    )
    _violates(
        "ck_orders_confirmed_snapshot",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        confirmed_snapshot=None,
    )


# windows (D80): a time needs its date; Latest is not before Earliest; FIX and Termin structure


@pytest.mark.parametrize("prefix", ["pickup", "delivery"])
def test_window_times_need_their_date(
    test_engine: Engine, customer: uuid.UUID, prefix: str
) -> None:
    for bound in ("earliest", "latest"):
        _violates(
            f"ck_orders_{prefix}_time_needs_date",
            _order,
            test_engine,
            customer,
            **{f"{prefix}_{bound}_time": time(8)},
        )


@pytest.mark.parametrize("prefix", ["pickup", "delivery"])
@pytest.mark.parametrize(
    "window",
    [
        (date(2026, 12, 12), time(12), date(2026, 12, 12), time(6)),
        (date(2026, 12, 12), None, date(2026, 12, 11), None),
        (date(2026, 12, 12), time(8), date(2026, 12, 11), time(23)),
    ],
)
def test_latest_before_earliest_is_rejected(
    test_engine: Engine,
    customer: uuid.UUID,
    prefix: str,
    window: tuple[date, time | None, date, time | None],
) -> None:
    e_date, e_time, l_date, l_time = window
    _violates(
        f"ck_orders_{prefix}_window_order",
        _order,
        test_engine,
        customer,
        **{
            f"{prefix}_earliest_date": e_date,
            f"{prefix}_earliest_time": e_time,
            f"{prefix}_latest_date": l_date,
            f"{prefix}_latest_time": l_time,
        },
    )


@pytest.mark.parametrize("prefix", ["pickup", "delivery"])
@pytest.mark.parametrize(
    "window",
    [
        (date(2026, 12, 12), time(6), date(2026, 12, 12), time(6)),  # an exact time
        (date(2026, 12, 12), time(23), date(2026, 12, 12), None),  # a date-only Latest: end of day
        (date(2026, 12, 12), None, date(2026, 12, 12), time(0)),  # a date-only Earliest: 00:00
        (date(2026, 12, 12), None, date(2026, 12, 12), None),  # the whole day
        (date(2026, 12, 12), None, None, None),  # incomplete (a draft)
        (None, None, date(2026, 12, 12), time(8)),
    ],
)
def test_valid_windows(
    test_engine: Engine,
    customer: uuid.UUID,
    prefix: str,
    window: tuple[date | None, time | None, date | None, time | None],
) -> None:
    e_date, e_time, l_date, l_time = window
    _order(
        test_engine,
        customer,
        **{
            f"{prefix}_earliest_date": e_date,
            f"{prefix}_earliest_time": e_time,
            f"{prefix}_latest_date": l_date,
            f"{prefix}_latest_time": l_time,
        },
    )


def _delivery(
    e: tuple[date, time | None], latest: tuple[date | None, time | None], time_type: str
) -> dict[str, Any]:
    return {
        "delivery_earliest_date": e[0],
        "delivery_earliest_time": e[1],
        "delivery_latest_date": latest[0],
        "delivery_latest_time": latest[1],
        "delivery_time_type": time_type,
    }


D12, D13 = date(2026, 12, 12), date(2026, 12, 13)


@pytest.mark.parametrize(
    "window",
    [
        _delivery((D12, None), (D13, None), "FIX"),  # two days
        _delivery((D12, time(8)), (D13, time(9)), "FIX"),
        _delivery((D12, time(8)), (D12, None), "FIX"),  # a time on one bound only
        _delivery((D12, None), (D12, time(9)), "FIX"),
    ],
)
def test_fix_must_be_one_day_with_both_or_neither_clock_time(
    test_engine: Engine, customer: uuid.UUID, window: dict[str, Any]
) -> None:
    _violates("ck_orders_delivery_fix", _order, test_engine, customer, **window)


@pytest.mark.parametrize(
    "window",
    [
        _delivery((D12, None), (D12, None), "FIX"),  # the whole day
        _delivery((D12, time(10)), (D12, time(10)), "FIX"),  # an exact time
        _delivery((D12, time(10)), (D12, time(12)), "FIX"),  # a range
        _delivery((D12, time(10)), (None, None), "FIX"),  # not complete yet
    ],
)
def test_fix_forms(test_engine: Engine, customer: uuid.UUID, window: dict[str, Any]) -> None:
    _order(test_engine, customer, **window)


def test_termin_needs_a_clock_time_on_latest(test_engine: Engine, customer: uuid.UUID) -> None:
    _violates(
        "ck_orders_delivery_termin",
        _order,
        test_engine,
        customer,
        **_delivery((D12, None), (D12, None), "TERMIN"),
    )
    _order(test_engine, customer, **_delivery((D12, None), (D12, time(14)), "TERMIN"))
    _order(test_engine, customer, **_delivery((D12, None), (None, None), "TERMIN"))
    # ETA and to-be-agreed have no structure rule
    _order(test_engine, customer, **_delivery((D12, None), (D13, None), "ETA"))
    _order(test_engine, customer, **_delivery((D12, None), (D13, None), "TO_BE_AGREED"))


def test_delivery_before_pickup_is_not_a_check(test_engine: Engine, customer: uuid.UUID) -> None:
    """Each window has its own time zone, so the database cannot judge it (domain does)."""
    _order(
        test_engine,
        customer,
        pickup_earliest_date=D13,
        pickup_latest_date=D13,
        delivery_earliest_date=D12,
        delivery_latest_date=D12,
        delivery_time_type="ETA",
    )


# declared value, cancel and reject reasons, self references


def test_declared_value(test_engine: Engine, customer: uuid.UUID) -> None:
    _order(test_engine, customer, declared_value_cents=0, declared_value_currency="EUR")
    _order(test_engine, customer)
    _violates(
        "ck_orders_declared_value",
        _order,
        test_engine,
        customer,
        declared_value_cents=-1,
        declared_value_currency="EUR",
    )
    _violates(
        "ck_orders_declared_value_currency_given",
        _order,
        test_engine,
        customer,
        declared_value_cents=100,
    )
    _violates(
        "ck_orders_declared_value_currency_given",
        _order,
        test_engine,
        customer,
        declared_value_currency="EUR",
    )
    _violates(
        "ck_orders_declared_value_currency",
        _order,
        test_engine,
        customer,
        declared_value_cents=100,
        declared_value_currency="eur",
    )


def test_cancel_reason_exists_exactly_when_cancelled_and_is_not_blank(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _violates(
        "ck_orders_cancel_reason",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        status="cancelled",
        cancel_reason="   ",
    )
    _violates(
        "ck_orders_cancel_reason",
        _order,
        test_engine,
        customer,
        place,
        base="open",
        cancel_reason="Demo",
    )


def test_reject_reason_exists_exactly_when_rejected_and_is_not_blank(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    _violates(
        "ck_orders_reject_reason",
        _order,
        test_engine,
        customer,
        status="rejected",
        reject_reason=" ",
    )
    _violates("ck_orders_reject_reason", _order, test_engine, customer, reject_reason="Demo")


@pytest.mark.parametrize(
    ("column", "constraint"),
    [
        ("caused_by_order_id", "ck_orders_caused_by_not_self"),
        ("copied_from_order_id", "ck_orders_copied_from_not_self"),
        ("split_from_order_id", "ck_orders_split_from_not_self"),
    ],
)
def test_an_order_does_not_refer_to_itself(
    test_engine: Engine, customer: uuid.UUID, column: str, constraint: str
) -> None:
    own = uuid.uuid4()
    _violates(constraint, _order, test_engine, customer, id=own, **{column: own})
    other = _order(test_engine, customer)
    _order(test_engine, customer, **{column: other})


def test_order_references_follow_d131_and_d132(test_engine: Engine, customer: uuid.UUID) -> None:
    original = _order(test_engine, customer)
    copy = _order(test_engine, customer, copied_from_order_id=original, caused_by_order_id=original)
    split = _order(test_engine, customer, split_from_order_id=original)
    # a split blocks the deletion of its original (RESTRICT)...
    _refused(
        test_engine, "fk_orders_split_from_order_id", "DELETE FROM orders WHERE id = :i", i=original
    )
    # ...and deleting the split releases it; a deleted draft clears the references to it
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": split})
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": original})
    with test_engine.connect() as conn:
        row = conn.execute(
            text("SELECT copied_from_order_id, caused_by_order_id FROM orders WHERE id = :i"),
            {"i": copy},
        ).one()
    assert tuple(row) == (None, None)


def test_register_rows_cannot_be_deleted_while_orders_use_them(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    _order(test_engine, customer, pickup_location_id=place)
    for table, row_id in (("customers", customer), ("locations", place)):
        with pytest.raises(IntegrityError, match="fk_orders_"), test_engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {table} WHERE id = :i"), {"i": row_id})


# --- only a draft or a quote is deleted


@pytest.mark.parametrize(
    ("status", "deletable"),
    [("draft", True), ("quote", True), ("quoted", False), ("received", False), ("rejected", False)],
)
def test_the_database_deletes_only_drafts_and_quotes(
    test_engine: Engine, customer: uuid.UUID, status: str, deletable: bool
) -> None:
    extra = {"reject_reason": "Demo"} if status == "rejected" else {}
    order = _order(test_engine, customer, status=status, **extra)
    statement = text("DELETE FROM orders WHERE id = :i")
    if deletable:
        with test_engine.begin() as conn:
            conn.execute(statement, {"i": order})
        assert _scalar(test_engine, "SELECT count(*) FROM orders WHERE id = :i", i=order) == 0
    else:
        _refused(test_engine, "is not deleted", "DELETE FROM orders WHERE id = :i", i=order)
        assert _scalar(test_engine, "SELECT count(*) FROM orders WHERE id = :i", i=order) == 1


@pytest.mark.parametrize(
    "status", ["open", "routed", "planned", "in_transit", "delivered", "invoiced", "cancelled"]
)
def test_the_database_never_deletes_an_order(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, status: str
) -> None:
    extra = {"cancel_reason": "Demo"} if status == "cancelled" else {}
    order = _order(test_engine, customer, place, base="open", status=status, **extra)
    with pytest.raises(IntegrityError, match="is not deleted"), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order})


# --- order lines


def _line(engine: Engine, order_id: uuid.UUID, line_no: int = 1, **kw: Any) -> uuid.UUID:
    return _insert(engine, "order_lines", order_id=order_id, line_no=line_no, **kw)


def test_a_line_may_be_empty_and_columns_say_what_they_mean(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    _line(test_engine, order)
    comments = {
        row.column_name: row.comment
        for row in _rows(
            test_engine,
            "SELECT a.attname AS column_name, col_description(a.attrelid, a.attnum) AS comment"
            " FROM pg_attribute a WHERE a.attrelid = 'order_lines'::regclass AND a.attnum > 0",
        )
    }
    assert "gross weight" in comments["weight_kg"].lower()
    for column in ("length_cm", "width_cm", "height_cm"):
        assert "per package" in comments[column].lower() and "centimetres" in comments[column]


def _rows(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(text(sql), params))


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("ck_order_lines_line_no", {"line_no": 0}),
        ("ck_order_lines_pallet_type", {"pallet_type": "EURO"}),
        ("ck_order_lines_quantity", {"quantity": 0}),
        ("ck_order_lines_inner_quantity", {"inner_quantity": 0}),
        ("ck_order_lines_dimensions", {"length_cm": 0}),
        ("ck_order_lines_dimensions", {"width_cm": -5}),
        ("ck_order_lines_dimensions", {"height_cm": 0}),
        ("ck_order_lines_weight", {"weight_kg": 0}),
        ("ck_order_lines_volume", {"volume_m3": 0}),
        ("ck_order_lines_declared_ldm", {"declared_ldm": 0}),
        ("ck_order_lines_declared_pallet_places", {"declared_pallet_places": 0}),
        ("ck_order_lines_description_not_blank", {"description": " "}),
        ("ck_order_lines_package_type_not_blank", {"package_type": ""}),
        ("ck_order_lines_inner_package_type_not_blank", {"inner_package_type": " "}),
    ],
)
def test_order_line_rejections(
    test_engine: Engine, customer: uuid.UUID, constraint: str, changes: dict[str, Any]
) -> None:
    order = _order(test_engine, customer)
    _violates(constraint, _line, test_engine, order, **{"line_no": 1, **changes})


def test_a_full_line_and_line_numbers_are_unique_per_order(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order, other = _order(test_engine, customer), _order(test_engine, customer)
    _line(
        test_engine,
        order,
        description="Demo printing paper",
        package_type="pallet",
        quantity=20,
        pallet_type="EUR",
        weight_kg=5000,
        volume_m3="30.5",
        declared_ldm="8.00",
        declared_pallet_places=20,
        length_cm=120,
        width_cm=80,
        height_cm=100,
        stackable=True,
        odour_sensitive=True,
    )
    _violates("uq_order_lines_order_line_no", _line, test_engine, order, 1)
    _line(test_engine, order, 2)
    _line(test_engine, other, 1)


def test_lines_follow_their_draft_when_it_is_deleted(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    _line(test_engine, order)
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order})
    assert _scalar(test_engine, "SELECT count(*) FROM order_lines") == 0


# --- dangerous goods


def _dg(engine: Engine, order_id: uuid.UUID, **kw: Any) -> uuid.UUID:
    return _insert(engine, "dangerous_goods", order_id=order_id, **kw)


def test_a_dangerous_goods_row_may_be_empty_and_a_full_one_is_accepted(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    _dg(test_engine, order)  # a draft
    line = _line(test_engine, order)
    _dg(
        test_engine,
        order,
        order_line_id=line,
        un_number="1263",
        proper_shipping_name="PAINT",
        hazard_class="3",
        packing_group="III",
        package_count=8,
        package_type="steel drum",
        quantity="1600",
        quantity_unit="l",
        transport_category=3,
        tunnel_code="anything (free text)",
        environmentally_hazardous=True,
        limited_quantity=True,
    )
    assert _scalar(test_engine, "SELECT subsidiary_hazards FROM dangerous_goods LIMIT 1") == []


def test_class_1_is_allowed_in_the_database_d110_stops_it_at_confirmation(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    _dg(test_engine, _order(test_engine, customer), hazard_class="1")


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("ck_dangerous_goods_un_number", {"un_number": "126"}),
        ("ck_dangerous_goods_un_number", {"un_number": "UN12"}),
        ("ck_dangerous_goods_hazard_class", {"hazard_class": "10"}),
        ("ck_dangerous_goods_hazard_class", {"hazard_class": "4"}),
        ("ck_dangerous_goods_packing_group", {"packing_group": "IV"}),
        ("ck_dangerous_goods_transport_category", {"transport_category": 5}),
        ("ck_dangerous_goods_transport_category", {"transport_category": -1}),
        ("ck_dangerous_goods_quantity_unit", {"quantity_unit": "t"}),
        ("ck_dangerous_goods_quantity", {"quantity": 0}),
        ("ck_dangerous_goods_package_count", {"package_count": 0}),
        ("ck_dangerous_goods_lq_eq", {"limited_quantity": True, "excepted_quantity": True}),
        ("ck_dangerous_goods_name_not_blank", {"proper_shipping_name": " "}),
        ("ck_dangerous_goods_package_type_not_blank", {"package_type": ""}),
        ("ck_dangerous_goods_tunnel_code_not_blank", {"tunnel_code": " "}),
    ],
)
def test_dangerous_goods_rejections(
    test_engine: Engine, customer: uuid.UUID, constraint: str, changes: dict[str, Any]
) -> None:
    _violates(constraint, _dg, test_engine, _order(test_engine, customer), **changes)


def test_subsidiary_hazards_are_classes(test_engine: Engine, customer: uuid.UUID) -> None:
    order = _order(test_engine, customer)
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO dangerous_goods (order_id, subsidiary_hazards)"
                " VALUES (:o, ARRAY['6.1', '8']::varchar[])"
            ),
            {"o": order},
        )
    _refused(
        test_engine,
        "ck_dangerous_goods_subsidiary_hazards",
        "INSERT INTO dangerous_goods (order_id, subsidiary_hazards)"
        " VALUES (:o, ARRAY['6.1', '12']::varchar[])",
        o=order,
    )


def test_a_dangerous_goods_row_belongs_to_a_line_of_its_own_order(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order, other = _order(test_engine, customer), _order(test_engine, customer)
    foreign_line = _line(test_engine, other)
    with pytest.raises(IntegrityError, match="fk_dangerous_goods_order_line"):
        _dg(test_engine, order, order_line_id=foreign_line)


def test_dangerous_goods_follow_their_draft_when_it_is_deleted(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    line = _line(test_engine, order)
    _dg(test_engine, order, order_line_id=line)
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order})
    assert _scalar(test_engine, "SELECT count(*) FROM dangerous_goods") == 0


# --- temperature requirements (D121)


def _temp(engine: Engine, order_id: uuid.UUID, **kw: Any) -> uuid.UUID:
    return _insert(engine, "temperature_requirements", order_id=order_id, **kw)


@pytest.mark.parametrize(
    "values",
    [
        {"temp_min_c": "2.0", "temp_max_c": "8.0"},  # a range only
        {"temp_max_c": "-18.0"},  # a one-sided limit
        {"temp_min_c": "2.0"},
        {"temp_setpoint_c": "4.0"},  # a setpoint only
        {"temp_setpoint_c": "4.0", "temp_min_c": "2.0", "temp_max_c": "8.0"},
        {"temp_setpoint_c": "2.0", "temp_min_c": "2.0", "temp_max_c": "8.0"},  # on the limit
        {"temp_setpoint_c": "8.0", "temp_min_c": "2.0", "temp_max_c": "8.0"},
        {"temp_min_c": "5.0", "temp_max_c": "5.0"},
        {"temp_setpoint_c": "4.0", "temp_max_c": "8.0", "temp_tolerance_min": 0},
        # no plausibility limits: the column holds what the customer asks
        {"temp_setpoint_c": "-99.9"},
        {"temp_min_c": "150.0", "temp_max_c": "300.0"},
    ],
)
def test_valid_temperature_requirements(
    test_engine: Engine, customer: uuid.UUID, values: dict[str, Any]
) -> None:
    _temp(test_engine, _order(test_engine, customer), **values)


@pytest.mark.parametrize(
    ("constraint", "values"),
    [
        ("ck_temperature_requirements_any_value", {}),
        ("ck_temperature_requirements_any_value", {"temp_tolerance_min": 30, "gdp": True}),
        ("ck_temperature_requirements_min_max", {"temp_min_c": "8.0", "temp_max_c": "2.0"}),
        (
            "ck_temperature_requirements_setpoint_in_range",
            {"temp_setpoint_c": "1.9", "temp_min_c": "2.0", "temp_max_c": "8.0"},
        ),
        (
            "ck_temperature_requirements_setpoint_in_range",
            {"temp_setpoint_c": "8.1", "temp_min_c": "2.0", "temp_max_c": "8.0"},
        ),
        (
            "ck_temperature_requirements_setpoint_in_range",
            {"temp_setpoint_c": "1.0", "temp_min_c": "2.0"},
        ),
        (
            "ck_temperature_requirements_setpoint_in_range",
            {"temp_setpoint_c": "9.0", "temp_max_c": "8.0"},
        ),
        (
            "ck_temperature_requirements_tolerance",
            {"temp_setpoint_c": "4.0", "temp_tolerance_min": -1},
        ),
    ],
)
def test_temperature_requirement_rejections(
    test_engine: Engine, customer: uuid.UUID, constraint: str, values: dict[str, Any]
) -> None:
    _violates(constraint, _temp, test_engine, _order(test_engine, customer), **values)


def test_one_temperature_requirement_per_order(test_engine: Engine, customer: uuid.UUID) -> None:
    order = _order(test_engine, customer)
    _temp(test_engine, order, temp_setpoint_c="4.0")
    _violates(
        "uq_temperature_requirements_order_id", _temp, test_engine, order, temp_setpoint_c="5.0"
    )
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order})
    assert _scalar(test_engine, "SELECT count(*) FROM temperature_requirements") == 0


# --- order_code_counters and the gap-free series (D130)


@pytest.fixture
def sessions(test_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=test_engine, expire_on_commit=False)


def test_the_series_starts_at_one_and_has_no_gaps(sessions: sessionmaker[Session]) -> None:
    codes = []
    for _ in range(5):
        with sessions() as session, session.begin():
            codes.append(allocate_order_code(session))
    assert codes == [f"FF-{n:06d}" for n in range(1, 6)]


def test_a_rolled_back_reservation_returns_its_number(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session, session.begin():
        assert allocate_order_code(session) == "FF-000001"
    with sessions() as session:
        assert allocate_order_code(session) == "FF-000002"
        session.rollback()  # the confirming transaction failed
    with sessions() as session, session.begin():
        assert allocate_order_code(session) == "FF-000002"  # not FF-000003: no gap


def test_a_failed_confirmation_leaves_no_gap(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID, place: uuid.UUID
) -> None:
    """The code and the order's new state go in one transaction: if saving the order fails, the
    reserved number goes back with it."""
    order = _order(test_engine, customer, place, load_type="PTL")
    with pytest.raises(IntegrityError), sessions() as session, session.begin():
        code = allocate_order_code(session)
        row = session.get(Order, order)
        assert row is not None
        row.order_code = code
        row.status = "open"  # no confirmation time and snapshot: the CHECKs refuse it
        session.flush()
    with sessions() as session, session.begin():
        assert allocate_order_code(session) == "FF-000001"


def test_concurrent_reservations_are_unique_and_gap_free(
    sessions: sessionmaker[Session],
) -> None:
    results: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            for _ in range(5):
                with sessions() as session, session.begin():
                    code = allocate_order_code(session)
                with lock:
                    results.append(code)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert sorted(results) == [f"FF-{n:06d}" for n in range(1, 31)]


def test_counter_table_checks(test_engine: Engine) -> None:
    _violates("ck_order_code_counters_next_number", _insert_counter, test_engine, "FF", 0)
    _violates("ck_order_code_counters_series", _insert_counter, test_engine, "f", 1)


def _insert_counter(engine: Engine, series: str, number: int) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO order_code_counters (series, next_number) VALUES (:s, :n)"),
            {"s": series, "n": number},
        )


# --- audit_log: append-only


def _audit(session: Session, order_id: uuid.UUID) -> None:
    write_audit(
        session,
        update_entries(
            AuditEntityType.ORDER, order_id, {"po_number": None}, {"po_number": "DEMO-PO-1"}
        ),
        changed_by=None,
        request_id=new_request_id(),
    )


def test_audit_entries_are_written_with_their_values(
    test_engine: Engine, sessions: sessionmaker[Session]
) -> None:
    order_id = uuid.uuid4()
    request = new_request_id()
    with sessions() as session, session.begin():
        write_audit(
            session,
            [
                create_entry(
                    AuditEntityType.ORDER, order_id, {"status": "draft", "po_number": None}
                ),
                *update_entries(
                    AuditEntityType.ORDER,
                    order_id,
                    {"status": "draft", "po_number": None},
                    {"status": "open", "po_number": "DEMO-PO-1"},
                ),
                delete_entry(AuditEntityType.ORDER_LINE, uuid.uuid4(), {"quantity": 20}),
            ],
            changed_by=None,
            request_id=request,
        )
    with sessions() as session:
        rows = list(session.query(AuditLog).order_by(AuditLog.id))
    assert [(r.action, r.field) for r in rows] == [
        ("create", None),
        ("update", "po_number"),
        ("update", "status"),
        ("delete", None),
    ]
    create, po, status, delete = rows
    assert create.old_value is None and create.new_value == {"status": "draft", "po_number": None}
    # a JSON null is a value ("was empty"), not the absence of one
    assert po.old_value is None and po.new_value == "DEMO-PO-1"
    assert (status.old_value, status.new_value) == ("draft", "open")
    assert delete.old_value == {"quantity": 20} and delete.new_value is None
    assert all(r.request_id == request and r.changed_at.tzinfo is not None for r in rows)
    assert all(r.changed_by is None for r in rows)
    # for an update a missing value is jsonb 'null', never SQL NULL
    sql = "SELECT count(*) FROM audit_log WHERE old_value IS NULL AND action = 'update'"
    assert _scalar(test_engine, sql) == 0


def test_audit_log_rows_cannot_be_updated_or_deleted(
    test_engine: Engine, sessions: sessionmaker[Session]
) -> None:
    with sessions() as session, session.begin():
        _audit(session, uuid.uuid4())
    for statement in (
        "UPDATE audit_log SET field = 'status'",
        "UPDATE audit_log SET new_value = '\"x\"'::jsonb",
        "DELETE FROM audit_log",
    ):
        _refused(test_engine, "append-only", statement)
    assert _scalar(test_engine, "SELECT count(*) FROM audit_log") == 1


def test_audit_log_row_shape(test_engine: Engine) -> None:
    def insert(**values: Any) -> None:
        columns = {"entity_type": "order", "entity_id": uuid.uuid4(), "request_id": uuid.uuid4()}
        columns |= values
        names = ", ".join(columns)
        binds = ", ".join(
            f":{k}" if not k.endswith("_value") else f"CAST(:{k} AS jsonb)" for k in columns
        )
        with test_engine.begin() as conn:
            conn.execute(text(f"INSERT INTO audit_log ({names}) VALUES ({binds})"), columns)

    insert(action="update", field="status", old_value='"draft"', new_value='"open"')
    insert(action="create", new_value="{}")
    insert(action="delete", old_value="{}")
    shape = "ck_audit_log_shape"
    for bad in (
        {"action": "update", "old_value": '"a"', "new_value": '"b"'},  # no field
        {"action": "update", "field": "f", "old_value": '"a"'},  # no new value
        {"action": "update", "field": "f", "new_value": '"b"'},  # no old value
        {"action": "create", "field": "f", "new_value": "{}"},
        {"action": "create", "old_value": "{}", "new_value": "{}"},
        {"action": "create"},
        {"action": "delete", "old_value": "{}", "new_value": "{}"},
        {"action": "delete"},
    ):
        _violates(shape, insert, **bad)
    _violates("ck_audit_log_action", insert, action="patch", new_value="{}")
    _violates(
        "ck_audit_log_entity_type", insert, action="create", new_value="{}", entity_type="invoice"
    )


# --- delete_order: the deletion mark in the log (D131)


def test_deleting_a_draft_leaves_a_mark_with_the_old_values(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer, customer_reference="DEMO-DRAFT", note_internal="Demo")
    line = _line(test_engine, order, description="Demo goods", quantity=3)
    dg = _dg(test_engine, order, order_line_id=line, un_number="1263")
    temp = _temp(test_engine, order, temp_min_c="2.0", temp_max_c="8.0")

    with sessions() as session, session.begin():
        request = delete_order(session, order, changed_by=None)

    for table in ("orders", "order_lines", "dangerous_goods", "temperature_requirements"):
        assert _scalar(test_engine, f"SELECT count(*) FROM {table}") == 0
    with sessions() as session:
        rows = {(r.entity_type, r.entity_id): r for r in session.query(AuditLog)}
    assert set(rows) == {
        ("order", order),
        ("order_line", line),
        ("dangerous_goods", dg),
        ("temperature_requirements", temp),
    }
    assert all(r.action == "delete" and r.request_id == request for r in rows.values())

    def old(kind: str, row_id: uuid.UUID) -> dict[str, Any]:
        value = rows[(kind, row_id)].old_value
        assert isinstance(value, dict)
        return value

    mark = old("order", order)
    assert mark["customer_reference"] == "DEMO-DRAFT" and mark["status"] == "draft"
    assert mark["customer_id"] == str(customer) and mark["note_internal"] == "Demo"
    assert old("order_line", line)["quantity"] == 3
    assert old("dangerous_goods", dg)["un_number"] == "1263"
    assert old("temperature_requirements", temp)["temp_max_c"] == "8.0"
    # the marks outlive their targets and cannot be removed
    with pytest.raises(IntegrityError, match="append-only"), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM audit_log"))


def test_a_quote_is_deleted_like_a_draft(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer, status="quote")
    with sessions() as session, session.begin():
        delete_order(session, order, changed_by=None)
    assert _scalar(test_engine, "SELECT count(*) FROM orders") == 0
    assert _scalar(test_engine, "SELECT count(*) FROM audit_log") == 1


def test_other_states_are_not_deleted_and_leave_no_mark(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID, place: uuid.UUID
) -> None:
    open_order = _order(test_engine, customer, place, base="open")
    quoted = _order(test_engine, customer, status="quoted")
    for order in (open_order, quoted):
        with pytest.raises(NotDeletable), sessions() as session, session.begin():
            delete_order(session, order, changed_by=None)
    assert _scalar(test_engine, "SELECT count(*) FROM orders") == 2
    assert _scalar(test_engine, "SELECT count(*) FROM audit_log") == 0


def test_the_deletion_mark_keeps_who_created_the_row_and_when(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    with sessions() as session, session.begin():
        delete_order(session, order, changed_by=None)
    with sessions() as session:
        (row,) = session.query(AuditLog).filter(AuditLog.entity_type == "order")
    mark = row.old_value
    assert isinstance(mark, dict)
    assert {"created_at", "created_by", "updated_at", "updated_by"} <= set(mark)
    assert mark["created_at"] is not None and mark["created_by"] is None


def test_deleting_a_draft_logs_the_references_it_clears(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    original = _order(test_engine, customer)
    both = _order(test_engine, customer, copied_from_order_id=original, caused_by_order_id=original)
    other = _order(test_engine, customer)
    copy_of_other = _order(test_engine, customer, copied_from_order_id=other)
    with sessions() as session, session.begin():
        request = delete_order(session, original, changed_by=None)
    rows = _rows(
        test_engine,
        "SELECT entity_id, action, field, old_value, new_value, request_id FROM audit_log"
        " ORDER BY id",
    )
    updates = [r for r in rows if r.action == "update"]
    assert [(r.entity_id, r.field, r.old_value, r.new_value) for r in updates] == [
        (both, "caused_by_order_id", str(original), None),
        (both, "copied_from_order_id", str(original), None),
    ]
    assert rows[0].action == "update" and rows[-1].action == "delete"  # before the deletion
    assert {r.request_id for r in rows} == {request}
    # the cleared references really are cleared; an unrelated reference is untouched
    assert (
        _scalar(test_engine, "SELECT copied_from_order_id FROM orders WHERE id = :i", i=both)
        is None
    )
    assert (
        _scalar(
            test_engine, "SELECT copied_from_order_id FROM orders WHERE id = :i", i=copy_of_other
        )
        == other
    )


def test_deleting_an_order_with_a_split_is_a_domain_error_not_a_database_error(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    original = _order(test_engine, customer)
    _order(test_engine, customer, split_from_order_id=original)
    with pytest.raises(DeletionBlocked) as error, sessions() as session, session.begin():
        delete_order(session, original, changed_by=None)
    assert error.value.blocks == (DeletionBlock.SPLIT_ORDERS,)
    assert error.value.code == "deletion_blocked" and NotDeletable.code == "not_deletable"
    assert _scalar(test_engine, "SELECT count(*) FROM orders") == 2
    assert _scalar(test_engine, "SELECT count(*) FROM audit_log") == 0


def test_deleting_a_missing_order(sessions: sessionmaker[Session]) -> None:
    with pytest.raises(LookupError), sessions() as session, session.begin():
        delete_order(session, uuid.uuid4(), changed_by=None)


def test_a_rolled_back_deletion_leaves_neither_the_deletion_nor_the_mark(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    with sessions() as session:
        delete_order(session, order, changed_by=None)
        session.rollback()
    assert _scalar(test_engine, "SELECT count(*) FROM orders") == 1
    assert _scalar(test_engine, "SELECT count(*) FROM audit_log") == 0


def test_column_values_cover_every_column(
    test_engine: Engine, sessions: sessionmaker[Session], customer: uuid.UUID
) -> None:
    order = _order(test_engine, customer)
    with sessions() as session:
        row = session.get(Order, order)
        assert row is not None
        values = column_values(row)
    assert {"id", "status", "customer_id", "updated_at", "confirmed_snapshot"} <= set(values)
    assert len(values) == len(Order.__table__.columns)


# --- customers (D80, D130)


def test_customer_order_settings(test_engine: Engine) -> None:
    plain = _customer(test_engine, "Demo Plain Oy")
    row = _rows(
        test_engine,
        "SELECT default_delivery_time_type, po_required, is_occasional"
        " FROM customers WHERE id = :i",
        i=plain,
    )[0]
    assert tuple(row) == (None, False, False)
    _customer(
        test_engine,
        "Demo Strict Oy",
        default_delivery_time_type="FIX",
        po_required=True,
        is_occasional=True,
    )
    _violates(
        "ck_customers_default_delivery_time_type",
        _customer,
        test_engine,
        "Demo Bad Oy",
        default_delivery_time_type="ASAP",
    )


# --- orders keep their code and their confirmation (triggers)


def _update_order(engine: Engine, order_id: uuid.UUID, sql: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE orders SET {sql} WHERE id = :id"), {"id": order_id, **params})


def _refused_update(engine: Engine, order_id: uuid.UUID, match: str, sql: str, **p: Any) -> None:
    with pytest.raises(IntegrityError, match=match):
        _update_order(engine, order_id, sql, **p)


def test_an_order_gets_its_code_once_and_keeps_it(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    fields = {
        k: v
        for k, v in CONFIRMED.items()
        if k not in ("status", "order_code", "confirmed_at", "confirmed_snapshot")
    }
    draft = _order(
        test_engine, customer, pickup_location_id=place, delivery_location_id=place, **fields
    )
    # draft -> open assigns the code (NULL -> value is allowed, once)
    _update_order(
        test_engine,
        draft,
        "status = 'open', order_code = 'FF-000501', confirmed_at = now(),"
        " confirmed_snapshot = '{}'::jsonb",
    )
    for sql in (
        "order_code = 'FF-000502'",
        "order_code = NULL, status = 'draft', confirmed_at = NULL, confirmed_snapshot = NULL",
        "order_code = NULL",
    ):
        _refused_update(test_engine, draft, "keeps its code FF-000501", sql)
    assert (
        _scalar(test_engine, "SELECT order_code FROM orders WHERE id = :i", i=draft) == "FF-000501"
    )
    # the same value and the other columns may be saved
    _update_order(test_engine, draft, "order_code = 'FF-000501', note_internal = 'Demo'")


@pytest.mark.parametrize("target", ["draft", "quote", "quoted", "received", "rejected"])
def test_a_coded_order_cannot_return_to_a_state_without_a_code(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID, target: str
) -> None:
    order = _order(test_engine, customer, place, base="open")
    extra = ", reject_reason = 'Demo'" if target == "rejected" else ""
    _refused_update(test_engine, order, "state without a code", f"status = :s{extra}", s=target)
    assert _scalar(test_engine, "SELECT status FROM orders WHERE id = :i", i=order) == "open"


def test_a_cancelled_order_keeps_its_code_and_a_quote_may_be_cancelled_with_one_given(
    test_engine: Engine, customer: uuid.UUID, place: uuid.UUID
) -> None:
    order = _order(test_engine, customer, place, base="open")
    _update_order(test_engine, order, "status = 'cancelled', cancel_reason = 'Demo'")
    _refused_update(
        test_engine, order, "state without a code", "status = 'draft', cancel_reason = NULL"
    )


def test_the_confirmation_is_fixed_once_set(
    test_engine: Engine,
    customer: uuid.UUID,
    place: uuid.UUID,
    add_user: Callable[..., Any],
) -> None:
    first = add_user(email=f"confirm-{uuid.uuid4()}@demo.example.com").id
    second = add_user(email=f"confirm-{uuid.uuid4()}@demo.example.com").id
    order = _order(test_engine, customer, place, base="open")
    # confirmed_by was empty: setting it once is fine, changing it is not
    _update_order(test_engine, order, "confirmed_by = :u", u=first)
    for sql, params in (
        ("confirmed_by = :u", {"u": second}),
        ("confirmed_by = NULL", {}),
        ("confirmed_at = now()", {}),
        ("confirmed_snapshot = '{\"x\": 1}'::jsonb", {}),
    ):
        _refused_update(test_engine, order, "confirmation of order", sql, **params)
    _update_order(test_engine, order, "confirmed_by = :u", u=first)  # unchanged value
    _update_order(test_engine, order, "note_internal = 'Demo', status = 'routed'")
    assert _scalar(test_engine, "SELECT confirmed_by FROM orders WHERE id = :i", i=order) == first


# --- audit_log and orders are never truncated


@pytest.mark.parametrize(
    "statement",
    [
        "TRUNCATE audit_log",
        "TRUNCATE orders CASCADE",
        # through a CASCADE from another table
        "TRUNCATE customers CASCADE",
        "TRUNCATE locations CASCADE",
        "TRUNCATE users CASCADE",
    ],
)
def test_truncate_of_audit_log_and_orders_is_refused_also_when_empty_or_cascaded(
    test_engine: Engine, statement: str
) -> None:
    with (
        pytest.raises(IntegrityError, match=r"not allowed|is not truncated"),
        test_engine.begin() as conn,
    ):
        conn.execute(text(statement))


def test_truncate_of_other_tables_still_works(test_engine: Engine) -> None:
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE order_lines, dangerous_goods, temperature_requirements"))


def test_the_test_cleanup_passes_the_guards_only_inside_its_own_transaction(
    test_engine: Engine, customer: uuid.UUID
) -> None:
    from tests.conftest import truncate

    _order(test_engine, customer)
    with test_engine.begin() as conn:
        truncate(conn, "customers")
    assert _scalar(test_engine, "SELECT count(*) FROM orders") == 0
    # the bypass was SET LOCAL: the next transaction is guarded again
    with pytest.raises(IntegrityError, match="is not truncated"), test_engine.begin() as conn:
        conn.execute(text("TRUNCATE orders CASCADE"))
    assert _scalar(test_engine, "SHOW session_replication_role") == "origin"


# --- the order code counter only grows


def test_the_counter_only_grows_and_is_not_deleted(test_engine: Engine) -> None:
    _insert_counter(test_engine, "FF", 5)
    update = "UPDATE order_code_counters SET next_number = :n WHERE series = 'FF'"
    with test_engine.begin() as conn:
        conn.execute(text(update), {"n": 5})  # unchanged
        conn.execute(text(update), {"n": 9})  # up
    _refused(test_engine, "only grows: 9 -> 8", update, n=8)
    _refused(test_engine, "only grows: 9 -> 1", update, n=1)
    _refused(test_engine, "is not deleted", "DELETE FROM order_code_counters")
    assert _scalar(test_engine, "SELECT next_number FROM order_code_counters") == 9


# --- every CHECK is mirrored by the domain (or is state, enum or system managed)

F = FindingCode

# CHECKs that the input values can break: the finding that `validate_for_save` (or, for the
# required values, `validate_for_confirmation`) gives before the database is reached.
MIRRORED_BY_FINDINGS: dict[str, FindingCode] = {
    "ck_orders_load_type_goods": F.LOAD_TYPE_NOT_ALLOWED,
    "ck_orders_customer_reference_not_blank": F.TEXT_BLANK,
    "ck_orders_po_number_not_blank": F.TEXT_BLANK,
    "ck_orders_pickup_reference_not_blank": F.TEXT_BLANK,
    "ck_orders_delivery_reference_not_blank": F.TEXT_BLANK,
    "ck_orders_declared_value": F.DECLARED_VALUE_NEGATIVE,
    "ck_orders_declared_value_currency": F.DECLARED_VALUE_CURRENCY_INVALID,
    "ck_orders_declared_value_currency_given": F.DECLARED_VALUE_INCOMPLETE,
    "ck_orders_caused_by_not_self": F.ORDER_REFERENCES_ITSELF,
    "ck_orders_copied_from_not_self": F.ORDER_REFERENCES_ITSELF,
    "ck_orders_split_from_not_self": F.ORDER_REFERENCES_ITSELF,
    "ck_orders_pickup_window_order": F.PICKUP_LATEST_BEFORE_EARLIEST,
    "ck_orders_delivery_window_order": F.DELIVERY_LATEST_BEFORE_EARLIEST,
    "ck_orders_delivery_fix": F.FIX_DAYS_DIFFER,
    "ck_orders_delivery_termin": F.TERMIN_NEEDS_CLOCK_TIME,
    "ck_order_lines_quantity": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_inner_quantity": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_dimensions": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_weight": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_volume": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_declared_ldm": F.LINE_VALUE_NOT_POSITIVE,
    "ck_orders_min_internal_height_m": F.MIN_INTERNAL_HEIGHT_NOT_POSITIVE,
    "ck_orders_incoterm_place": F.INCOTERM_PLACE_WITHOUT_CODE,
    "ck_order_lines_declared_pallet_places": F.LINE_VALUE_NOT_POSITIVE,
    "ck_order_lines_description_not_blank": F.TEXT_BLANK,
    "ck_order_lines_package_type_not_blank": F.TEXT_BLANK,
    "ck_order_lines_inner_package_type_not_blank": F.TEXT_BLANK,
    "ck_dangerous_goods_un_number": F.DG_UN_INVALID,
    "ck_dangerous_goods_hazard_class": F.DG_CLASS_INVALID,
    "ck_dangerous_goods_packing_group": F.DG_PACKING_GROUP_INVALID,
    "ck_dangerous_goods_transport_category": F.DG_CATEGORY_INVALID,
    "ck_dangerous_goods_quantity": F.DG_QUANTITY_NOT_POSITIVE,
    "ck_dangerous_goods_package_count": F.DG_PACKAGES_NOT_POSITIVE,
    "ck_dangerous_goods_lq_eq": F.DG_LIMITED_AND_EXCEPTED,
    "ck_dangerous_goods_quantity_unit": F.DG_UNIT_INVALID,
    "ck_dangerous_goods_subsidiary_hazards": F.DG_SUBSIDIARY_HAZARD_INVALID,
    "ck_dangerous_goods_name_not_blank": F.TEXT_BLANK,
    "ck_dangerous_goods_package_type_not_blank": F.TEXT_BLANK,
    "ck_dangerous_goods_tunnel_code_not_blank": F.TEXT_BLANK,
    "ck_temperature_requirements_any_value": F.TEMPERATURE_EMPTY,
    "ck_temperature_requirements_min_max": F.TEMPERATURE_MIN_ABOVE_MAX,
    "ck_temperature_requirements_setpoint_in_range": F.TEMPERATURE_SETPOINT_OUTSIDE_RANGE,
    "ck_temperature_requirements_tolerance": F.TEMPERATURE_TOLERANCE_NEGATIVE,
    # required from state open on: the confirmation's findings
    "ck_orders_load_type_required": F.MISSING_LOAD_TYPE,
    "ck_orders_confirmed_pickup": F.MISSING_PICKUP_LOCATION,
    "ck_orders_confirmed_delivery": F.MISSING_DELIVERY_LOCATION,
}

# CHECKs the input cannot break: an enum value (the input is typed with the enum), a value the
# state machine or the service sets (code, confirmation, reasons, line numbers), a time that only
# exists inside a window bound (a TimeBound always has its date).
NOT_REACHABLE_FROM_INPUT: frozenset[str] = frozenset(
    {
        "ck_orders_status",
        "ck_orders_order_type",
        "ck_orders_load_type",
        "ck_orders_source",
        "ck_orders_incoterm_code",
        "ck_orders_incoterm_version",
        "ck_orders_goods_category",
        "ck_orders_high_value_category",
        "ck_orders_payer_source",
        "ck_orders_payer_party",
        "ck_orders_department_source",
        "ck_orders_department_source_given",
        "ck_orders_pickup_instruction_visibility",
        "ck_orders_delivery_instruction_visibility",
        "ck_orders_delivery_time_type",
        "ck_order_lines_pallet_type",
        "ck_orders_order_code_format",
        "ck_orders_order_code_state",
        "ck_orders_confirmed_at_state",
        "ck_orders_confirmed_snapshot",
        "ck_orders_cancel_reason",
        "ck_orders_reject_reason",
        "ck_orders_pickup_time_needs_date",
        "ck_orders_delivery_time_needs_date",
        "ck_order_lines_line_no",
    }
)

MIRRORED_TABLES = ("orders", "order_lines", "dangerous_goods", "temperature_requirements")


def test_every_check_is_mirrored_by_a_finding_or_cannot_be_reached_from_input(
    test_engine: Engine,
) -> None:
    rows = _rows(
        test_engine,
        "SELECT conname FROM pg_constraint WHERE contype = 'c'"
        " AND conrelid::regclass::text = ANY(:tables)",
        tables=list(MIRRORED_TABLES),
    )
    checks = {r.conname for r in rows}
    assert checks == set(MIRRORED_BY_FINDINGS) | NOT_REACHABLE_FROM_INPUT, (
        "a CHECK was added or removed: mirror it in validate_for_save or list it as unreachable"
    )
    assert not set(MIRRORED_BY_FINDINGS) & NOT_REACHABLE_FROM_INPUT


def test_the_orderers_flags_apply_while_there_is_no_payer(test_engine: Engine) -> None:
    """D138: the reference and PO flags are the payer's, and the orderer's without a payer."""
    from db.orders import OrderData, order_input
    from domain.order_states import OrderStatus

    orderer = _customer(test_engine, "Demo Orderer Oy", po_required=True)
    payer = _customer(test_engine, "Demo Payer Oy", customer_reference_required=True)
    with Session(test_engine) as session:
        alone = order_input(
            session,
            OrderData(fields={"customer_id": orderer, "payer_customer_id": None}),
            status=OrderStatus.DRAFT,
            order_id=None,
        )
        paid = order_input(
            session,
            OrderData(fields={"customer_id": orderer, "payer_customer_id": payer}),
            status=OrderStatus.DRAFT,
            order_id=None,
        )
    assert (alone.customer_po_required, alone.customer_reference_required) == (True, False)
    assert (paid.customer_po_required, paid.customer_reference_required) == (False, True)
