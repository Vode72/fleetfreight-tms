import re
from enum import StrEnum
from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint

from db.models import (
    Carrier,
    CarrierInsurance,
    Contact,
    Customer,
    CustomerReference,
    Driver,
    DriverQualification,
    Location,
    in_list,
)
from domain.countries import validate_country
from domain.insurance import InsuranceType
from domain.locations import LocationType
from domain.parties import (
    EORI_PATTERN,
    LANGUAGE_PATTERN,
    VAT_ID_PATTERN,
    CarrierType,
    ContactRole,
    CustomerReferenceType,
    CustomerType,
    DriverEmployment,
    carrier_display_name,
    employment_matches_carrier,
    validate_carrier_customer_link,
    validate_email,
    validate_eori,
    validate_language,
    validate_name,
    validate_phone,
    validate_vat_id,
)
from domain.qualifications import DriverQualificationType

_VERSIONS = Path(__file__).parents[1] / "migrations/versions"
MIGRATION = _VERSIONS / "c52d8e3f1a47_create_parties_and_locations.py"
SUPPLEMENT = _VERSIONS / "2208fb77958d_customer_profile_contacts_and_carrier_.py"
# CHECK lists redefined by a later revision: the latest one must match the domain.
LATEST_MIGRATION = {
    "ck_locations_type": _VERSIONS / "988966e62624_parking_and_border_crossing_details.py",
    "ck_customer_references_type": SUPPLEMENT,
    "ck_contacts_role": _VERSIONS / "e6c13b8a5f27_contact_change_log_and_customs_role.py",
    "ck_carrier_insurances_type": SUPPLEMENT,
}

# (model, constraint name, column, domain enum)
ENUM_CHECKS = [
    (Customer, "ck_customers_type", "type", CustomerType),
    (Location, "ck_locations_type", "type", LocationType),
    (Carrier, "ck_carriers_type", "type", CarrierType),
    (Driver, "ck_drivers_employment", "employment", DriverEmployment),
    (DriverQualification, "ck_driver_qualifications_type", "type", DriverQualificationType),
    (CustomerReference, "ck_customer_references_type", "type", CustomerReferenceType),
    (Contact, "ck_contacts_role", "role", ContactRole),
    (CarrierInsurance, "ck_carrier_insurances_type", "type", InsuranceType),
]


def test_allowed_values() -> None:
    assert [v.value for v in CustomerType] == ["customer", "own_company"]
    assert [v.value for v in CarrierType] == ["own", "subcontractor"]
    assert [v.value for v in DriverEmployment] == ["own", "subcontractor_named"]
    assert {v.value for v in LocationType} == {
        "customer_site",
        "terminal",
        "port",
        "depot",
        "workshop",
        "wash",
        "inspection",
        "parking",
        "rail_terminal",
        "fuel",
        "customs_office",
        "border_crossing",
    }
    assert {v.value for v in DriverQualificationType} == {
        "adr_basic",
        "adr_tank",
        "adr_class1",
        "adr_class7",
        "driving_licence_c",
        "driving_licence_ce",
        "professional_competence",
        "tachograph_card",
        "gdp",
    }


@pytest.mark.parametrize(("model", "name", "column", "enum"), ENUM_CHECKS)
def test_model_and_migration_check_lists_match_domain(
    model: type, name: str, column: str, enum: type[StrEnum]
) -> None:
    """Model and migration CHECK lists must list exactly the domain values."""
    checks = {
        c.name: str(c.sqltext)
        for c in model.__table__.constraints  # type: ignore[attr-defined]
        if isinstance(c, CheckConstraint) and isinstance(c.name, str)
    }
    expected = in_list(column, enum)
    assert checks[name] == expected
    # The migration splits long strings over several lines; join them before comparing.
    path = LATEST_MIGRATION.get(name, MIGRATION)
    migration = re.sub(r'"\s*"', "", path.read_text(encoding="utf-8"))
    assert f'"{expected}"' in migration
    # Independent of in_list: every domain value appears in the CHECK as a quoted literal.
    for value in enum:
        assert f"'{value.value}'" in checks[name]


@pytest.mark.parametrize("value", ["FI", "DE", "EE", "AX", "IT", "SE"])
def test_valid_country(value: str) -> None:
    assert validate_country(value) == value


@pytest.mark.parametrize("value", ["", "fi", "FIN", "F", "F1", "FI ", "FI\n"])
def test_invalid_country(value: str) -> None:
    with pytest.raises(ValueError):
        validate_country(value)


def test_validate_name_trims_and_rejects_blank() -> None:
    assert validate_name("  Demo Freight Oy ") == "Demo Freight Oy"
    for blank in ("", "   "):
        with pytest.raises(ValueError):
            validate_name(blank)


def test_employment_matches_carrier() -> None:
    assert employment_matches_carrier(DriverEmployment.OWN, CarrierType.OWN)
    assert employment_matches_carrier(
        DriverEmployment.SUBCONTRACTOR_NAMED, CarrierType.SUBCONTRACTOR
    )
    assert not employment_matches_carrier(DriverEmployment.OWN, CarrierType.SUBCONTRACTOR)
    assert not employment_matches_carrier(DriverEmployment.SUBCONTRACTOR_NAMED, CarrierType.OWN)


def test_carrier_customer_link_rules_d73() -> None:
    validate_carrier_customer_link(CarrierType.OWN, CustomerType.OWN_COMPANY)
    validate_carrier_customer_link(CarrierType.SUBCONTRACTOR, None)
    with pytest.raises(ValueError):
        validate_carrier_customer_link(
            CarrierType.OWN, CustomerType.CUSTOMER
        )  # not the own company
    with pytest.raises(ValueError):
        validate_carrier_customer_link(CarrierType.OWN, None)
    with pytest.raises(ValueError):
        validate_carrier_customer_link(CarrierType.SUBCONTRACTOR, CustomerType.OWN_COMPANY)
    with pytest.raises(ValueError):
        validate_carrier_customer_link(CarrierType.SUBCONTRACTOR, CustomerType.CUSTOMER)


def test_carrier_display_name_reads_the_customer_for_the_own_carrier() -> None:
    assert carrier_display_name("Demo Sub Oy", None) == "Demo Sub Oy"
    assert carrier_display_name(None, "Demo Freight Oy") == "Demo Freight Oy"
    with pytest.raises(ValueError):
        carrier_display_name(None, None)


def test_new_allowed_values_d122_d123_d125() -> None:
    assert [v.value for v in CustomerReferenceType] == [
        "customer_number",
        "supplier_number",
        "other",
    ]
    assert [v.value for v in ContactRole] == [
        "orders",
        "invoicing",
        "operations",
        "site",
        "customs",
        "other",
    ]
    assert [v.value for v in InsuranceType] == ["cargo", "liability"]


@pytest.mark.parametrize("pattern", [LANGUAGE_PATTERN, VAT_ID_PATTERN, EORI_PATTERN])
def test_patterns_are_written_out_in_the_migration(pattern: str) -> None:
    """The migration repeats the domain patterns (it is frozen); they must stay identical."""
    assert f'r"{pattern}"' in SUPPLEMENT.read_text(encoding="utf-8")


def test_contact_validators() -> None:
    assert validate_language("fi") == "fi"
    assert validate_email(" orders@demo.example.com ") == "orders@demo.example.com"
    assert validate_phone("+999 100 0101") == "+999 100 0101"
    assert validate_phone("040-1234567") == "040-1234567"
    for fn, value in (
        (validate_language, "FI"),
        (validate_language, "fin"),
        (validate_email, "orders@demo"),
        (validate_email, "two@@demo.example.com"),
        (validate_phone, "12345"),
        (validate_phone, "+999 abc 0101"),
    ):
        with pytest.raises(ValueError):
            fn(value)


def test_ids_are_normalized() -> None:
    assert validate_vat_id("fi 1234 5678") == "FI12345678"
    assert validate_eori("de demo0201") == "DEDEMO0201"
    for fn, value in (
        (validate_vat_id, "12345678"),
        (validate_eori, "FI"),
        (validate_vat_id, "F1"),
    ):
        with pytest.raises(ValueError):
            fn(value)


def test_phone_and_email_fit_their_columns() -> None:
    """No database CHECK for these two (Toni 7.12.2026): the validator keeps the column sizes."""
    assert validate_phone("+" + "1" * 29) == "+" + "1" * 29  # 30 characters
    with pytest.raises(ValueError):
        validate_phone("+" + "1" * 30)
    local = "a" * 64
    domain = ".".join(["b" * 58] * 3) + ".example.com"
    address = f"{local}@{domain}"
    assert len(address) <= 254
    assert validate_email(address) == address
    with pytest.raises(ValueError):
        validate_email("a" * 250 + "@b.fi")


def test_email_rejects_a_run_of_dots_quickly() -> None:
    import time

    start = time.perf_counter()
    with pytest.raises(ValueError):
        validate_email("a@" + "." * 240 + " ")
    with pytest.raises(ValueError):
        validate_email("a@b..fi")
    assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize("pattern", [LANGUAGE_PATTERN, VAT_ID_PATTERN, EORI_PATTERN])
def test_check_patterns_hold_no_quote(pattern: str) -> None:
    """The patterns are pasted into SQL CHECK text: a quote would break it."""
    assert "'" not in pattern
