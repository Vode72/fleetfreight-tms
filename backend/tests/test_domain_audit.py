import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum

import pytest

from domain.audit import (
    IGNORED_FIELDS,
    PERSONAL_FIELDS,
    REDACTED,
    AuditAction,
    AuditEntityType,
    create_entry,
    delete_entry,
    new_request_id,
    to_json,
    update_entries,
)

ID = uuid.uuid4()
ORDER = AuditEntityType.ORDER


class Color(StrEnum):
    RED = "red"


def test_entity_types_follow_d129_and_d130() -> None:
    assert {t.value for t in AuditEntityType} == {
        "order",
        "order_line",
        "dangerous_goods",
        "temperature_requirements",
        "trip",
        "node",
        "leg",
        "job",
        "hold",
        "node_appointment",
        "customer",
        "carrier",
        "department",
        "location",
        "contact",
    }


def test_update_makes_one_entry_per_changed_field_with_the_old_value() -> None:
    entries = update_entries(
        ORDER,
        ID,
        {"status": "draft", "po_number": None, "load_type": "PTL"},
        {"status": "open", "po_number": "DEMO-PO-1", "load_type": "PTL"},
    )
    assert [(e.field, e.old_value, e.new_value) for e in entries] == [
        ("po_number", None, "DEMO-PO-1"),
        ("status", "draft", "open"),
    ]
    assert all(e.action is AuditAction.UPDATE and e.has_old and e.has_new for e in entries)
    assert all(e.entity_type is ORDER and e.entity_id == ID for e in entries)


def test_no_change_no_entries() -> None:
    assert update_entries(ORDER, ID, {"a": 1, "b": "x"}, {"a": 1, "b": "x"}) == []


def test_equal_decimals_are_no_change_and_values_are_plain_strings() -> None:
    assert update_entries(ORDER, ID, {"kg": Decimal("1.50")}, {"kg": Decimal("1.5")}) == []
    (entry,) = update_entries(ORDER, ID, {"kg": Decimal("1.50")}, {"kg": Decimal("2E+3")})
    assert (entry.old_value, entry.new_value) == ("1.50", "2000")


def test_audit_columns_are_not_logged() -> None:
    old = {"note": "a", "updated_at": 1, "updated_by": 1, "created_at": 1, "created_by": 1}
    new = {"note": "b", "updated_at": 2, "updated_by": 2, "created_at": 2, "created_by": 2}
    assert [e.field for e in update_entries(ORDER, ID, old, new)] == ["note"]
    assert {"created_at", "updated_at", "created_by", "updated_by"} == IGNORED_FIELDS
    assert [e.field for e in update_entries(ORDER, ID, old, new, ignored=())] == [
        "created_at",
        "created_by",
        "note",
        "updated_at",
        "updated_by",
    ]


def test_update_needs_the_same_fields() -> None:
    with pytest.raises(ValueError):
        update_entries(ORDER, ID, {"a": 1}, {"b": 1})


def test_create_entry_holds_the_new_values_and_no_old_value() -> None:
    entry = create_entry(ORDER, ID, {"status": "draft", "updated_at": 1, "note": None})
    assert entry.action is AuditAction.CREATE and entry.field is None
    assert entry.new_value == {"status": "draft", "note": None}
    assert entry.has_new and not entry.has_old


def test_delete_entry_keeps_the_old_values_d131() -> None:
    entry = delete_entry(ORDER, ID, {"status": "draft", "customer_reference": "DEMO-1"})
    assert entry.action is AuditAction.DELETE and entry.field is None
    assert entry.old_value == {"status": "draft", "customer_reference": "DEMO-1"}
    assert entry.has_old and not entry.has_new


def test_delete_entry_keeps_the_audit_columns() -> None:
    values = {"status": "draft", "created_at": 1, "created_by": 2, "updated_at": 3, "updated_by": 4}
    entry = delete_entry(ORDER, ID, values)
    assert entry.old_value == values
    # an explicit ignore list still works
    assert delete_entry(ORDER, ID, values, ignored=IGNORED_FIELDS).old_value == {"status": "draft"}


def test_comparison_tells_bool_from_int() -> None:
    changes: list[tuple[dict[str, object], dict[str, object]]] = [
        ({"a": True}, {"a": 1}),
        ({"a": 0}, {"a": False}),
        ({"a": 1}, {"a": True}),
    ]
    for old, new in changes:
        (entry,) = update_entries(ORDER, ID, old, new)
        assert (entry.old_value, entry.new_value) == (old["a"], new["a"])
    assert update_entries(ORDER, ID, {"a": True}, {"a": True}) == []
    assert update_entries(ORDER, ID, {"a": 2}, {"a": 2}) == []
    assert update_entries(ORDER, ID, {"a": 1}, {"a": Decimal("1.0")}) == []  # still equal numbers


def test_to_json() -> None:
    other = uuid.uuid4()
    aware = datetime(2026, 12, 8, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    assert to_json(
        {
            "n": None,
            "b": True,
            "i": 3,
            "s": "x",
            "d": Decimal("8.00"),
            "day": date(2026, 12, 8),
            "t": time(6, 30),
            "ts": aware,
            "id": other,
            "e": Color.RED,
            "list": [Decimal("1.5"), None],
            "set": {"b", "a"},
        }
    ) == {
        "n": None,
        "b": True,
        "i": 3,
        "s": "x",
        "d": "8.00",
        "day": "2026-12-08",
        "t": "06:30:00",
        "ts": "2026-12-08T10:00:00+00:00",  # UTC (rule 5)
        "id": str(other),
        "e": "red",
        "list": ["1.5", None],
        "set": ["a", "b"],
    }


def test_to_json_refuses_what_it_cannot_log() -> None:
    with pytest.raises(ValueError):
        to_json(datetime(2026, 12, 8, 12, 0))  # naive
    with pytest.raises(ValueError):
        to_json(Decimal("NaN"))
    with pytest.raises(TypeError):
        to_json(object())
    with pytest.raises(TypeError):
        to_json(1.5)  # no float: not even in a log


def test_new_request_ids_differ() -> None:
    assert new_request_id() != new_request_id()
    assert datetime.now(UTC).tzinfo is not None


def test_personal_data_of_a_contact_never_reaches_the_log() -> None:
    """D150: the log cannot be cleaned, so it only tells that such a field changed."""
    contact = AuditEntityType.CONTACT
    assert PERSONAL_FIELDS[contact] == {"name", "title", "phone", "email"}
    old = {
        "name": "Demo Old",
        "title": "Demo Title",
        "phone": None,
        "email": "old@demo.example.com",
        "role": "orders",
        "language": None,
    }
    new = {
        "name": "Demo New",
        "title": "Demo Title",
        "phone": "+999 100 0101",
        "email": None,
        "role": "customs",
        "language": "fi",
    }
    entries = update_entries(contact, ID, old, new)
    assert {e.field: (e.old_value, e.new_value) for e in entries} == {
        "name": (REDACTED, REDACTED),
        "phone": (REDACTED, REDACTED),
        "email": (REDACTED, REDACTED),
        "role": ("orders", "customs"),
        "language": (None, "fi"),
    }
    created = create_entry(contact, ID, new)
    deleted = delete_entry(contact, ID, old)
    hidden = dict.fromkeys(("name", "title", "phone", "email"), REDACTED)
    assert created.new_value == {**hidden, "role": "customs", "language": "fi"}
    assert deleted.old_value == {**hidden, "role": "orders", "language": None}
    # The other rows keep their values, fields of the same name included.
    named = create_entry(AuditEntityType.CUSTOMER, ID, {"name": "Demo Oy"})
    assert named.new_value == {"name": "Demo Oy"}
