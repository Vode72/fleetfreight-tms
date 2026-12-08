"""Constraints of the 2B supplement (D122, D123, D125) against the migrated PostgreSQL schema."""

from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, text

from tests.conftest import truncate
from tests.test_registers_db import (
    _carrier,
    _customer,
    _driver,
    _insert,
    _location,
    _own_carrier,
    _rejected,
)

pytestmark = pytest.mark.usefixtures("clean_registers")


# --- customers (D122)


def test_customer_profile_accepted(test_engine: Engine) -> None:
    customer = _customer(
        test_engine,
        vat_id="FIDEMO0101",
        eori="FIDEMO0101",
        street="Demo Mill Road 5",
        postal_code="45100",
        city="Kouvola",
        billing_street="Demo Invoice Box 101",
        billing_postal_code="00100",
        billing_city="Helsinki",
        billing_country="FI",
        payment_terms_days=30,
        credit_limit_cents=50_000_000,
        note_internal="Demo note",
        note_documents="Demo document note",
    )
    with test_engine.connect() as conn:
        row = conn.execute(
            text("SELECT payment_terms_days, credit_limit_cents FROM customers WHERE id = :id"),
            {"id": customer},
        ).one()
    assert tuple(row) == (30, 50_000_000)


def test_profile_columns_are_optional(test_engine: Engine) -> None:
    _customer(test_engine)  # an existing row without a profile stays valid


@pytest.mark.parametrize(
    "values",
    [
        {"postal_code": "4510"},  # FI: five digits
        {"billing_country": "fi"},
        {"billing_country": "FI", "billing_postal_code": "ABC12"},
        {"payment_terms_days": -1},
        {"payment_terms_days": 366},
        {"credit_limit_cents": -1},
        {"vat_id": "fi12345678"},
        {"vat_id": "12345678"},
        {"eori": "FI"},
    ],
)
def test_customer_profile_rejected(test_engine: Engine, values: dict[str, Any]) -> None:
    _rejected(_customer, test_engine, **values)


def test_foreign_postal_codes_are_free_form(test_engine: Engine) -> None:
    _customer(test_engine, "Demo Norge AS", country="NO", postal_code="1771")
    _customer(test_engine, "Demo B Oy", billing_country="SE", billing_postal_code="111 22")
    # Payment terms 0 = due immediately; credit limit 0 = no credit.
    _customer(test_engine, "Demo C Oy", payment_terms_days=0, credit_limit_cents=0)


def test_customer_references(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    _insert(
        test_engine,
        "customer_references",
        customer_id=customer,
        type="supplier_number",
        value="S-1",
    )
    _insert(
        test_engine,
        "customer_references",
        customer_id=customer,
        type="customer_number",
        value="S-1",
    )
    # Same type and value twice, an unknown type, a blank value.
    _rejected(
        _insert,
        test_engine,
        "customer_references",
        customer_id=customer,
        type="supplier_number",
        value="S-1",
    )
    _rejected(
        _insert, test_engine, "customer_references", customer_id=customer, type="vat", value="X"
    )
    _rejected(
        _insert, test_engine, "customer_references", customer_id=customer, type="other", value=" "
    )


# --- contacts (D123)


def _contact(engine: Engine, **kw: Any) -> Any:
    values = {"name": "Demo Contact A", "role": "orders", **kw}
    return _insert(engine, "contacts", **values)


def test_contact_has_exactly_one_subject(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    carrier = _carrier(test_engine)
    location = _location(test_engine)
    _contact(test_engine, customer_id=customer)
    _contact(test_engine, carrier_id=carrier)
    _contact(test_engine, location_id=location, role="site")
    _rejected(_contact, test_engine)
    _rejected(_contact, test_engine, customer_id=customer, carrier_id=carrier, name="Demo B")


def test_one_primary_contact_per_subject_and_role(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    other = _customer(test_engine, "Demo B Oy")
    _contact(test_engine, customer_id=customer, is_primary=True)
    # Another role, another subject and a non-primary contact are fine.
    _contact(test_engine, customer_id=customer, name="Demo B", role="invoicing", is_primary=True)
    _contact(test_engine, customer_id=other, is_primary=True)
    _contact(test_engine, customer_id=customer, name="Demo C", is_primary=False)
    _rejected(_contact, test_engine, customer_id=customer, name="Demo D", is_primary=True)


def test_archived_primary_frees_the_slot(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    first = _contact(test_engine, customer_id=customer, is_primary=True)
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE contacts SET archived_at = now() WHERE id = :id"), {"id": first})
    _contact(test_engine, customer_id=customer, name="Demo B", is_primary=True)


@pytest.mark.parametrize(
    "values",
    [
        {"role": "sales"},
        {"name": " "},
        {"title": ""},
        {"language": "FI"},
    ],
)
def test_contact_rejected(test_engine: Engine, values: dict[str, Any]) -> None:
    customer = _customer(test_engine)
    _rejected(_contact, test_engine, customer_id=customer, **values)


def test_contact_details_accepted(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    _contact(
        test_engine,
        customer_id=customer,
        title="Logistics coordinator",
        phone="+999 100 0101",
        email="orders@demo-paper.example.com",
        language="sv",
    )


def test_contact_subject_cannot_be_deleted(test_engine: Engine) -> None:
    customer = _customer(test_engine)
    _contact(test_engine, customer_id=customer)
    with pytest.raises(Exception, match="fk_contacts_customer_id"), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM customers WHERE id = :id"), {"id": customer})


# --- carriers and drivers (D123, D125)


def test_subcontractor_has_its_own_vat_id(test_engine: Engine) -> None:
    _carrier(test_engine, vat_id="FIDEMO0302", note_internal="Demo", note_documents="Demo")
    _rejected(_carrier, test_engine, "Demo B Oy", vat_id="fidemo")


def test_own_carrier_reads_its_vat_id_from_the_customer_row(test_engine: Engine) -> None:
    _rejected(_own_carrier, test_engine, vat_id="FIDEMO0001")
    with test_engine.begin() as conn:
        truncate(conn, "customers")
    _own_carrier(test_engine)


def test_driver_contact_details(test_engine: Engine) -> None:
    carrier = _own_carrier(test_engine)
    _driver(
        test_engine,
        carrier,
        phone="+999 200 0001",
        email="aalto@demo-freight.example.com",
        instruction_language="fi",
    )
    _rejected(_driver, test_engine, carrier, "Demo Driver C", instruction_language="FI")


def test_location_notes(test_engine: Engine) -> None:
    _location(test_engine, note_internal="Demo gate code", note_documents="Demo: ring at gate")


# --- carrier_insurances (D125)


def _insurance(engine: Engine, carrier: Any, **kw: Any) -> Any:
    values = {
        "carrier_id": carrier,
        "type": "cargo",
        "valid_from": date(2026, 1, 1),
        "valid_until": date(2026, 12, 31),
        **kw,
    }
    return _insert(engine, "carrier_insurances", **values)


def test_insurance_periods_do_not_overlap_per_type(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    _insurance(
        test_engine, carrier, limit_cents=10_000_000, currency="EUR", insurer="Demo Vakuutus Oy"
    )
    # The same days as liability insurance, and the next cargo period from the following day.
    _insurance(test_engine, carrier, type="liability")
    _insurance(test_engine, carrier, valid_from=date(2027, 1, 1), valid_until=date(2027, 12, 31))
    _rejected(
        _insurance,
        test_engine,
        carrier,
        valid_from=date(2026, 12, 31),
        valid_until=date(2027, 1, 30),
    )
    # Another carrier may have the same days.
    _insurance(test_engine, _carrier(test_engine, "Demo B Oy"))


@pytest.mark.parametrize(
    "values",
    [
        {"type": "vehicle"},
        {"valid_from": date(2027, 1, 1)},  # after valid_until
        {"limit_cents": 100},  # without a currency
        {"currency": "EUR"},  # without a limit
        {"limit_cents": 0, "currency": "EUR"},
        {"limit_cents": 100, "currency": "eur"},
        {"insurer": " "},
        {"policy_number": ""},
    ],
)
def test_insurance_rejected(test_engine: Engine, values: dict[str, Any]) -> None:
    _rejected(_insurance, test_engine, _carrier(test_engine), **values)


def test_liability_column_is_gone(test_engine: Engine) -> None:
    with test_engine.connect() as conn:
        columns = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name = 'carriers'"
                )
            ).scalars()
        )
    assert "liability_insurance_valid_until" not in columns


def test_phone_and_email_shape_is_not_a_database_rule(test_engine: Engine) -> None:
    """Phone and email are checked in the domain and the API only (Toni 7.12.2026)."""
    customer = _customer(test_engine)
    _contact(test_engine, customer_id=customer, phone="ext. 12", email="orders at demo")
    _driver(test_engine, _own_carrier(test_engine), email="aalto", phone="123")
