"""The order vocabulary and the link between the domain values and the database (2C-1a)."""

import re
from datetime import date, time
from enum import StrEnum
from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint

from db.models import (
    AuditLog,
    Customer,
    DangerousGood,
    Hold,
    Order,
    OrderLine,
    in_list,
)
from domain.audit import AuditAction, AuditEntityType
from domain.departments import DepartmentSource
from domain.holds import HoldCategory, HoldSource, HoldType
from domain.lines import ADR_CLASSES
from domain.order_codes import ORDER_CODE_PATTERN
from domain.order_states import CONFIRMED_STATES, NO_CODE_STATES, OrderStatus
from domain.orders import (
    CURRENCY_PATTERN,
    PATTERNS,
    TRANSPORT_CATEGORIES,
    UN_NUMBER_PATTERN,
    DangerousQuantityUnit,
    FreightTerms,
    GoodsCategory,
    HighValueCategory,
    Incoterm,
    InstructionVisibility,
    LoadType,
    OrderSource,
    OrderType,
    PackingGroup,
    PalletType,
    PayerSource,
    is_valid_adr_class,
    is_valid_un_number,
    one_day_window,
)
from domain.time_types import TimeType

MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/f0973a95e87f_orders_order_lines_dangerous_goods_.py"
)
# D138: the loading and unloading references and their CHECKs.
MIN_HEIGHT_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/669eaf58aa6d_minimum_internal_height_of_an_order.py"
)
INCOTERM_MIGRATION = (
    Path(__file__).parents[1] / "migrations/versions/afd52caafc14_incoterms_as_the_payer_basis.py"
)
DEPARTMENT_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/c4d81f6e2b37_departments_and_the_paying_company.py"
)
EVENTS_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/a40171232e09_events_responsibilities_and_appointments.py"
)
CONTACT_LOG_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/e6c13b8a5f27_contact_change_log_and_customs_role.py"
)
REFERENCE_MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/b7e2c41d9a05_order_loading_and_unloading_references.py"
)

# (model, constraint name, column, domain enum)
ENUM_CHECKS = [
    (Order, "ck_orders_status", "status", OrderStatus),
    (Order, "ck_orders_order_type", "order_type", OrderType),
    (Order, "ck_orders_load_type", "load_type", LoadType),
    (Order, "ck_orders_source", "source", OrderSource),
    (Order, "ck_orders_incoterm_code", "incoterm_code", Incoterm),
    (Order, "ck_orders_goods_category", "goods_category", GoodsCategory),
    (Order, "ck_orders_high_value_category", "high_value_category", HighValueCategory),
    (Order, "ck_orders_payer_source", "payer_source", PayerSource),
    (Order, "ck_orders_department_source", "department_source", DepartmentSource),
    (
        Order,
        "ck_orders_pickup_instruction_visibility",
        "pickup_instruction_visibility",
        InstructionVisibility,
    ),
    (
        Order,
        "ck_orders_delivery_instruction_visibility",
        "delivery_instruction_visibility",
        InstructionVisibility,
    ),
    (Order, "ck_orders_delivery_time_type", "delivery_time_type", TimeType),
    (Customer, "ck_customers_default_delivery_time_type", "default_delivery_time_type", TimeType),
    (OrderLine, "ck_order_lines_pallet_type", "pallet_type", PalletType),
    (DangerousGood, "ck_dangerous_goods_packing_group", "packing_group", PackingGroup),
    (DangerousGood, "ck_dangerous_goods_quantity_unit", "quantity_unit", DangerousQuantityUnit),
    (AuditLog, "ck_audit_log_entity_type", "entity_type", AuditEntityType),
    (AuditLog, "ck_audit_log_action", "action", AuditAction),
    (Hold, "ck_holds_hold_type", "hold_type", HoldType),
    (Hold, "ck_holds_category", "category", HoldCategory),
    (Hold, "ck_holds_source", "source", HoldSource),
]


def _checks(model: type) -> dict[str, str]:
    return {
        c.name: str(c.sqltext)
        for c in model.__table__.constraints  # type: ignore[attr-defined]
        if isinstance(c, CheckConstraint) and isinstance(c.name, str)
    }


def _migration_text() -> str:
    # The migration splits long strings over several lines; join them before comparing.
    migrations = (
        MIGRATION,
        REFERENCE_MIGRATION,
        MIN_HEIGHT_MIGRATION,
        INCOTERM_MIGRATION,
        DEPARTMENT_MIGRATION,
        CONTACT_LOG_MIGRATION,
        EVENTS_MIGRATION,
    )
    text = "\n".join(m.read_text(encoding="utf-8") for m in migrations)
    return re.sub(r'"\s*"', "", text)


@pytest.mark.parametrize(("model", "name", "column", "enum"), ENUM_CHECKS)
def test_model_and_migration_check_lists_match_domain(
    model: type, name: str, column: str, enum: type[StrEnum]
) -> None:
    expected = in_list(column, enum)
    assert _checks(model)[name] == expected
    assert f'"{expected}"' in _migration_text()
    for value in enum:  # independent of in_list
        assert f"'{value.value}'" in _checks(model)[name]


def test_every_new_check_constraint_is_written_out_in_the_migration() -> None:
    """The migration is frozen and cannot import the models: its CHECK texts equal the models'."""
    migration = _migration_text()
    for model in (Order, OrderLine, DangerousGood, AuditLog, Hold):
        for name, text in _checks(model).items():
            assert f'"{text}"' in migration or f"'{text}'" in migration, name


def test_adr_classes_and_transport_categories_match_the_checks() -> None:
    checks = _checks(DangerousGood)
    hazard = checks["ck_dangerous_goods_hazard_class"]
    assert set(re.findall(r"'([^']+)'", hazard)) == set(ADR_CLASSES)
    subsidiary = checks["ck_dangerous_goods_subsidiary_hazards"]
    assert set(re.findall(r"'([^']+)'", subsidiary)) == set(ADR_CLASSES)
    category = checks["ck_dangerous_goods_transport_category"]
    assert [int(n) for n in re.findall(r"\d", category)] == list(TRANSPORT_CATEGORIES)
    assert TRANSPORT_CATEGORIES == (0, 1, 2, 3, 4)


def test_state_sets_match_the_checks() -> None:
    checks = _checks(Order)
    no_code = checks["ck_orders_order_code_state"]
    assert set(re.findall(r"'([^']+)'", no_code)) == {s.value for s in NO_CODE_STATES}
    confirmed = checks["ck_orders_confirmed_at_state"]
    assert set(re.findall(r"'([^']+)'", confirmed)) == {s.value for s in CONFIRMED_STATES}
    assert set(OrderStatus) == NO_CODE_STATES | CONFIRMED_STATES
    assert not NO_CODE_STATES & CONFIRMED_STATES


@pytest.mark.parametrize("pattern", PATTERNS)
def test_patterns_are_in_the_models_and_the_migration(pattern: str) -> None:
    assert any(pattern in text for text in _checks(DangerousGood).values()) or any(
        pattern in text for text in _checks(Order).values()
    )
    assert pattern in _migration_text()


def test_order_code_pattern_is_in_the_check_and_the_migration() -> None:
    assert ORDER_CODE_PATTERN in _checks(Order)["ck_orders_order_code_format"]
    assert ORDER_CODE_PATTERN in _migration_text()


def test_allowed_values() -> None:
    assert [v.value for v in OrderType] == [
        "goods",
        "empty_load_unit",
        "maintenance",
        "washing",
        "inspection",
        "transfer",
    ]
    assert [v.value for v in LoadType] == ["FTL", "PTL", "LTL"]
    assert [v.value for v in OrderSource] == ["manual", "template", "email", "agent", "edi"]
    assert [v.value for v in FreightTerms] == ["prepaid", "collect", "third_party"]
    assert {v.value for v in HighValueCategory} == {
        "alcohol",
        "tobacco",
        "electronics",
        "pharmaceuticals",
        "valuables",
    }
    assert [v.value for v in PackingGroup] == ["I", "II", "III"]
    assert [v.value for v in PayerSource] == ["incoterm", "order_rule", "manual"]
    assert len(Incoterm) == 11  # Incoterms 2020


def test_un_numbers_and_classes() -> None:
    assert is_valid_un_number("1263")
    for bad in ("126", "12633", "UN1263", "12a3", "", "1263\n"):
        assert not is_valid_un_number(bad)
    assert UN_NUMBER_PATTERN == r"^[0-9]{4}$"
    assert is_valid_adr_class("4.1") and is_valid_adr_class("1")  # class 1 is valid data (D110)
    assert not is_valid_adr_class("10") and not is_valid_adr_class("4")
    assert CURRENCY_PATTERN == r"^[A-Z]{3}$"


def test_snapshot_and_copy_field_lists_name_order_columns() -> None:
    from db.models import Order
    from domain.orders import CONFIRMED_SNAPSHOT_FIELDS, NOT_COPIED_FIELDS

    columns = set(Order.__table__.columns.keys())
    assert set(CONFIRMED_SNAPSHOT_FIELDS) <= columns
    assert columns >= NOT_COPIED_FIELDS
    # D138: a copy leaves out the shipment's own values and keeps the rest
    assert {"customer_reference", "po_number", "pickup_reference", "delivery_reference"} <= (
        NOT_COPIED_FIELDS
    )
    assert not {"customer_id", "load_type", "note_internal"} & NOT_COPIED_FIELDS


def test_a_copys_window_is_the_one_day_given() -> None:
    day = date(2026, 12, 28)
    assert one_day_window("pickup", day, time(6), time(12)) == {
        "pickup_earliest_date": day,
        "pickup_earliest_time": time(6),
        "pickup_latest_date": day,
        "pickup_latest_time": time(12),
    }
    assert set(one_day_window("delivery", None).values()) == {None}
