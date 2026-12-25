"""Customers, carriers, drivers and contacts (R6, D20, D54, D59, D122, D123, D125). Pure domain
module.

The allowed values are stored in the database (see the CHECK constraints in db/models.py and the
migration); tests/test_domain_parties.py keeps both in step.
"""

import re
from enum import StrEnum


class CustomerType(StrEnum):
    CUSTOMER = "customer"
    # The operating company itself; payer of internal orders (D54). At most one row (database);
    # exactly one is ensured by the seed and later the service layer.
    OWN_COMPANY = "own_company"


class CarrierType(StrEnum):
    OWN = "own"
    SUBCONTRACTOR = "subcontractor"


class DriverEmployment(StrEnum):
    OWN = "own"
    # A named driver of a subcontractor. Unnamed subcontractor work has no driver at all (D20).
    SUBCONTRACTOR_NAMED = "subcontractor_named"


class CustomerReferenceType(StrEnum):
    """Identifiers of a customer in other systems (D122)."""

    # The customer's account number in the customer's own system.
    CUSTOMER_NUMBER = "customer_number"
    # Our supplier number at the customer.
    SUPPLIER_NUMBER = "supplier_number"
    OTHER = "other"


class ContactRole(StrEnum):
    """What a contact person is contacted about (D123)."""

    ORDERS = "orders"
    INVOICING = "invoicing"
    OPERATIONS = "operations"
    SITE = "site"
    CUSTOMS = "customs"
    OTHER = "other"


# Database CHECK patterns (PostgreSQL and Python read them alike); the validators below use the
# same patterns, so the CHECK and the service layer cannot drift apart. Email and phone are
# checked here and in the API only, not in the database.
# Language of messages and instructions: an ISO 639-1 code (fi, en, sv, de, pl, lt, ...).
LANGUAGE_PATTERN = r"^[a-z]{2}$"
# VAT ID: an EU-style country prefix and 2-13 letters or digits (e.g. FI12345678).
VAT_ID_PATTERN = r"^[A-Z]{2}[0-9A-Z]{2,13}$"
# EORI number: a country prefix and up to 15 letters or digits (D48).
EORI_PATTERN = r"^[A-Z]{2}[0-9A-Z]{1,15}$"
# A shape check only; whether the address works is not ours to decide.
# The domain labels exclude the dot, so a long run of dots cannot make the match backtrack.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$"
# An optional leading +, then digits, spaces and hyphens (at most 30 characters, the column size).
PHONE_PATTERN = r"^\+?[0-9][0-9 -]{4,27}[0-9]$"


def _match(pattern: str, value: str, message: str) -> str:
    if not re.fullmatch(pattern, value):
        raise ValueError(message)
    return value


def validate_language(value: str) -> str:
    return _match(LANGUAGE_PATTERN, value, "language must be a two-letter ISO 639-1 code")


def validate_vat_id(value: str) -> str:
    """Stored without spaces, upper case."""
    normalized = value.replace(" ", "").upper()
    return _match(VAT_ID_PATTERN, normalized, "VAT ID: a country prefix and 2-13 letters or digits")


def validate_eori(value: str) -> str:
    normalized = value.replace(" ", "").upper()
    return _match(EORI_PATTERN, normalized, "EORI: a country prefix and 1-15 letters or digits")


EMAIL_MAX_LENGTH = 254  # the column size (and the practical limit of an address)


def validate_email(value: str) -> str:
    stripped = value.strip()
    if len(stripped) > EMAIL_MAX_LENGTH:
        raise ValueError("email address is too long")
    return _match(EMAIL_PATTERN, stripped, "not an email address")


def validate_phone(value: str) -> str:
    return _match(PHONE_PATTERN, value.strip(), "not a phone number")


def validate_name(value: str) -> str:
    """Names are stored trimmed and must not be empty."""
    stripped = value.strip()
    if not stripped:
        raise ValueError("name must not be empty")
    return stripped


def employment_matches_carrier(employment: DriverEmployment, carrier_type: CarrierType) -> bool:
    """An own driver belongs to the own carrier, a named subcontractor driver to a subcontractor.

    Spans two tables, so the database cannot check it with a CHECK constraint; services that
    create drivers must call this.
    """
    expected = CarrierType.OWN if employment is DriverEmployment.OWN else CarrierType.SUBCONTRACTOR
    return carrier_type is expected


def validate_carrier_customer_link(
    carrier_type: CarrierType, customer_type: CustomerType | None
) -> None:
    """D73: the own carrier points to the own company's customer row, a subcontractor to none.

    `customer_type` is the type of the referenced customer row, or None when there is no link.
    The database checks the link's presence (CHECK on carriers) but not the referenced row's
    type, because that spans two tables; services and the seed must call this.
    """
    if carrier_type is CarrierType.OWN:
        if customer_type is not CustomerType.OWN_COMPANY:
            raise ValueError("the own carrier must reference the own company's customer row")
    elif customer_type is not None:
        raise ValueError("a subcontractor must not reference a customer row")


def carrier_display_name(carrier_name: str | None, customer_name: str | None) -> str:
    """The own carrier has no name or business ID of its own (D73): read them from the customer.

    A subcontractor carries its own name. Exactly one of the two sources is expected.
    """
    name = carrier_name if carrier_name is not None else customer_name
    if name is None:
        raise ValueError("carrier has neither a name nor a linked customer")
    return name


def validate_billing_address(
    *, street: str | None, postal_code: str | None, city: str | None, country: str | None
) -> None:
    """All empty = the visiting address (D122); otherwise an invoice needs a street (or a post
    office box) and a city. An empty country is the customer's own."""
    if any((street, postal_code, city, country)) and not (street and city):
        raise ValueError("a billing address needs a street and a city, or stays empty")
