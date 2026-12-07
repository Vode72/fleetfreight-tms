"""customer profile, contacts and carrier insurances

2B supplement before 2C-1 (D122, D123, D125, D121; terms D64 as refined on 5.12.2026):

- customers: visiting and billing address, payment terms, credit limit, VAT ID, EORI and notes;
  new table customer_references
- contacts for a customer, a carrier or a location (exactly one subject, one primary per subject
  and role)
- carriers: VAT ID (empty on the own carrier, which reads its IDs from the own company's customer
  row) and notes; locations: notes; drivers: phone, email and instruction language
- carrier_insurances: validity periods per carrier and type. The former column
  carriers.liability_insurance_valid_until is moved into liability rows and dropped. Its start
  was never recorded: a moved row starts on the day the carrier row was created, or on its end
  day if that is earlier.
- routing_preferences: the via point (port or rail terminal) and the border crossing get their
  own names: gateway_location_* -> via_point_*, via_location_* -> crossing_location_*.

The allowed values and patterns are written out here (a migration is frozen); the domain modules
hold the same values and tests keep them in step.

Downgrade: the latest liability period of each carrier goes back to the column; cargo periods,
contacts, references and the new columns are dropped with their values.

Revision ID: 2208fb77958d
Revises: a8a8f66f0125
Create Date: 2026-12-07
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2208fb77958d"
down_revision: str | None = "a8a8f66f0125"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LANGUAGE = r"^[a-z]{2}$"
VAT_ID = r"^[A-Z]{2}[0-9A-Z]{2,13}$"
EORI = r"^[A-Z]{2}[0-9A-Z]{1,15}$"
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE = r"^\+?[0-9][0-9 -]{4,28}[0-9]$"


def _matches(column: str, pattern: str) -> str:
    return f"{column} IS NULL OR {column} ~ '{pattern}'"


def _not_blank(column: str) -> str:
    return f"{column} IS NULL OR btrim({column}) <> ''"


def _timestamps() -> list[sa.Column[Any]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def _notes(table: str) -> None:
    op.add_column(table, sa.Column("note_internal", sa.Text(), nullable=True))
    op.add_column(table, sa.Column("note_documents", sa.Text(), nullable=True))


def upgrade() -> None:
    # --- customers (D122)
    for name, type_ in (
        ("vat_id", sa.String(15)),
        ("eori", sa.String(17)),
        ("street", sa.String(200)),
        ("postal_code", sa.String(20)),
        ("city", sa.String(100)),
        ("billing_street", sa.String(200)),
        ("billing_postal_code", sa.String(20)),
        ("billing_city", sa.String(100)),
        ("billing_country", sa.String(2)),
        ("payment_terms_days", sa.SmallInteger()),
        ("credit_limit_cents", sa.BigInteger()),
    ):
        op.add_column("customers", sa.Column(name, type_, nullable=True))
    _notes("customers")
    op.create_check_constraint(
        "ck_customers_postal_code_fi",
        "customers",
        "country <> 'FI' OR postal_code IS NULL OR postal_code ~ '^[0-9]{5}$'",
    )
    op.create_check_constraint(
        "ck_customers_billing_country",
        "customers",
        "billing_country IS NULL OR billing_country ~ '^[A-Z]{2}$'",
    )
    op.create_check_constraint(
        "ck_customers_billing_postal_code_fi",
        "customers",
        "billing_country IS DISTINCT FROM 'FI' OR billing_postal_code IS NULL"
        " OR billing_postal_code ~ '^[0-9]{5}$'",
    )
    op.create_check_constraint(
        "ck_customers_payment_terms_days",
        "customers",
        "payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365",
    )
    op.create_check_constraint(
        "ck_customers_credit_limit",
        "customers",
        "credit_limit_cents IS NULL OR credit_limit_cents >= 0",
    )
    op.create_check_constraint("ck_customers_vat_id", "customers", _matches("vat_id", VAT_ID))
    op.create_check_constraint("ck_customers_eori", "customers", _matches("eori", EORI))

    op.create_table(
        "customer_references",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("value", sa.String(length=100), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "type IN ('customer_number', 'other', 'supplier_number')",
            name="ck_customer_references_type",
        ),
        sa.CheckConstraint("btrim(value) <> ''", name="ck_customer_references_value_not_blank"),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name="fk_customer_references_customer_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customer_references"),
        sa.UniqueConstraint(
            "customer_id", "type", "value", name="uq_customer_references_customer_type_value"
        ),
    )
    op.create_index("ix_customer_references_customer_id", "customer_references", ["customer_id"])

    # --- contacts (D123)
    op.create_table(
        "contacts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=True),
        sa.Column("carrier_id", sa.UUID(), nullable=True),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("language", sa.String(length=2), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "num_nonnulls(customer_id, carrier_id, location_id) = 1",
            name="ck_contacts_one_subject",
        ),
        sa.CheckConstraint(
            "role IN ('invoicing', 'operations', 'orders', 'other', 'site')",
            name="ck_contacts_role",
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_contacts_name_not_blank"),
        sa.CheckConstraint(_not_blank("title"), name="ck_contacts_title_not_blank"),
        sa.CheckConstraint(_matches("phone", PHONE), name="ck_contacts_phone"),
        sa.CheckConstraint(_matches("email", EMAIL), name="ck_contacts_email"),
        sa.CheckConstraint(_matches("language", LANGUAGE), name="ck_contacts_language"),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name="fk_contacts_customer_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"], ["carriers.id"], name="fk_contacts_carrier_id", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["location_id"], ["locations.id"], name="fk_contacts_location_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_contacts"),
    )
    op.create_index(
        "uq_contacts_one_primary",
        "contacts",
        [sa.text("coalesce(customer_id, carrier_id, location_id)"), "role"],
        unique=True,
        postgresql_where=sa.text("is_primary AND archived_at IS NULL"),
    )
    op.create_index("ix_contacts_customer_id", "contacts", ["customer_id"])
    op.create_index("ix_contacts_carrier_id", "contacts", ["carrier_id"])
    op.create_index("ix_contacts_location_id", "contacts", ["location_id"])

    # --- carriers, locations and drivers (D121, D123, D125)
    op.add_column("carriers", sa.Column("vat_id", sa.String(15), nullable=True))
    _notes("carriers")
    op.create_check_constraint("ck_carriers_vat_id", "carriers", _matches("vat_id", VAT_ID))
    # The own carrier reads its VAT ID from the own company's customer row, like its business ID.
    op.drop_constraint("ck_carriers_identity_source", "carriers", type_="check")
    op.create_check_constraint(
        "ck_carriers_identity_source",
        "carriers",
        "(type = 'own' AND name IS NULL AND business_id IS NULL AND vat_id IS NULL"
        " AND country IS NULL)"
        " OR (type <> 'own' AND name IS NOT NULL AND country IS NOT NULL)",
    )
    _notes("locations")
    op.add_column("drivers", sa.Column("phone", sa.String(30), nullable=True))
    op.add_column("drivers", sa.Column("email", sa.String(254), nullable=True))
    op.add_column("drivers", sa.Column("instruction_language", sa.String(2), nullable=True))
    op.create_check_constraint("ck_drivers_phone", "drivers", _matches("phone", PHONE))
    op.create_check_constraint("ck_drivers_email", "drivers", _matches("email", EMAIL))
    op.create_check_constraint(
        "ck_drivers_instruction_language", "drivers", _matches("instruction_language", LANGUAGE)
    )

    # --- carrier_insurances (D125)
    op.create_table(
        "carrier_insurances",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("carrier_id", sa.UUID(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("insurer", sa.String(length=200), nullable=True),
        sa.Column("policy_number", sa.String(length=100), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("limit_cents", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("type IN ('cargo', 'liability')", name="ck_carrier_insurances_type"),
        sa.CheckConstraint("valid_from <= valid_until", name="ck_carrier_insurances_period"),
        sa.CheckConstraint(
            "(limit_cents IS NULL) = (currency IS NULL)",
            name="ck_carrier_insurances_limit_currency",
        ),
        sa.CheckConstraint(
            "limit_cents IS NULL OR limit_cents > 0", name="ck_carrier_insurances_limit"
        ),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="ck_carrier_insurances_currency"
        ),
        sa.CheckConstraint(_not_blank("insurer"), name="ck_carrier_insurances_insurer_not_blank"),
        sa.CheckConstraint(
            _not_blank("policy_number"), name="ck_carrier_insurances_policy_number_not_blank"
        ),
        postgresql.ExcludeConstraint(
            (sa.column("carrier_id"), "="),
            (sa.column("type"), "="),
            (sa.text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_carrier_insurances_no_overlap",
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name="fk_carrier_insurances_carrier_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_carrier_insurances"),
    )
    op.create_index("ix_carrier_insurances_carrier_id", "carrier_insurances", ["carrier_id"])
    op.execute(
        "INSERT INTO carrier_insurances (id, carrier_id, type, valid_from, valid_until)"
        " SELECT gen_random_uuid(), id, 'liability',"
        " least(created_at::date, liability_insurance_valid_until), liability_insurance_valid_until"
        " FROM carriers WHERE liability_insurance_valid_until IS NOT NULL"
    )
    op.drop_column("carriers", "liability_insurance_valid_until")

    # --- routing_preferences: via point and border crossing (D64 as refined on 5.12.2026)
    op.drop_constraint("ck_routing_preferences_legs", "routing_preferences", type_="check")
    op.drop_constraint("fk_routing_preferences_gateway", "routing_preferences", type_="foreignkey")
    op.drop_constraint("fk_routing_preferences_via", "routing_preferences", type_="foreignkey")
    for old, new in (
        ("gateway_location_id", "via_point_id"),
        ("gateway_location_type", "via_point_type"),
        ("via_location_id", "crossing_location_id"),
        ("via_location_type", "crossing_location_type"),
    ):
        op.alter_column("routing_preferences", old, new_column_name=new)
    op.execute(
        "ALTER INDEX ix_routing_preferences_gateway_location_id"
        " RENAME TO ix_routing_preferences_via_point_id"
    )
    op.execute(
        "ALTER INDEX ix_routing_preferences_via_location_id"
        " RENAME TO ix_routing_preferences_crossing_location_id"
    )
    op.create_foreign_key(
        "fk_routing_preferences_via_point",
        "routing_preferences",
        "locations",
        ["via_point_id", "via_point_type"],
        ["id", "type"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_routing_preferences_crossing",
        "routing_preferences",
        "locations",
        ["crossing_location_id", "crossing_location_type"],
        ["id", "type"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_routing_preferences_legs",
        "routing_preferences",
        _legs("via_point_id", "via_point_type", "crossing_location_id", "crossing_location_type"),
    )


def _legs(point_id: str, point_type: str, crossing_id: str, crossing_type: str) -> str:
    """ck_routing_preferences_legs as in 6b0acbaf3f8c, with the column names given."""
    return (
        f"({point_id} IS NULL) = ({point_type} IS NULL)"
        " AND (line_route_id IS NULL) = (line_route_mode IS NULL)"
        " AND (onward_route_id IS NULL) = (onward_route_mode IS NULL)"
        f" AND ({crossing_id} IS NULL) = ({crossing_type} IS NULL)"
        f" AND ({point_id} IS NULL"
        f" OR {point_type} IN ('port', 'rail_terminal'))"
        " AND (line_route_id IS NULL OR line_route_mode = 'ferry')"
        " AND (onward_route_id IS NULL OR onward_route_mode = 'rail')"
        f" AND ({crossing_id} IS NULL OR {crossing_type} = 'border_crossing')"
        f" AND ({point_id} IS NOT NULL OR {crossing_id} IS NOT NULL)"
        f" AND (line_route_id IS NULL OR {point_id} IS NOT NULL)"
        " AND ((onward_mode = 'rail') = (onward_route_id IS NOT NULL))"
        f" AND (onward_route_id IS NULL OR {point_id} IS NOT NULL)"
    )


def downgrade() -> None:
    op.drop_constraint("ck_routing_preferences_legs", "routing_preferences", type_="check")
    op.drop_constraint(
        "fk_routing_preferences_via_point", "routing_preferences", type_="foreignkey"
    )
    op.drop_constraint("fk_routing_preferences_crossing", "routing_preferences", type_="foreignkey")
    op.execute(
        "ALTER INDEX ix_routing_preferences_via_point_id"
        " RENAME TO ix_routing_preferences_gateway_location_id"
    )
    op.execute(
        "ALTER INDEX ix_routing_preferences_crossing_location_id"
        " RENAME TO ix_routing_preferences_via_location_id"
    )
    for old, new in (
        ("gateway_location_id", "via_point_id"),
        ("gateway_location_type", "via_point_type"),
        ("via_location_id", "crossing_location_id"),
        ("via_location_type", "crossing_location_type"),
    ):
        op.alter_column("routing_preferences", new, new_column_name=old)
    op.create_foreign_key(
        "fk_routing_preferences_gateway",
        "routing_preferences",
        "locations",
        ["gateway_location_id", "gateway_location_type"],
        ["id", "type"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_routing_preferences_via",
        "routing_preferences",
        "locations",
        ["via_location_id", "via_location_type"],
        ["id", "type"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_routing_preferences_legs",
        "routing_preferences",
        _legs(
            "gateway_location_id", "gateway_location_type", "via_location_id", "via_location_type"
        ),
    )

    op.add_column(
        "carriers", sa.Column("liability_insurance_valid_until", sa.Date(), nullable=True)
    )
    op.execute(
        "UPDATE carriers c SET liability_insurance_valid_until = i.valid_until"
        " FROM (SELECT carrier_id, max(valid_until) AS valid_until FROM carrier_insurances"
        " WHERE type = 'liability' GROUP BY carrier_id) i WHERE i.carrier_id = c.id"
    )
    op.drop_table("carrier_insurances")

    op.drop_constraint("ck_drivers_instruction_language", "drivers", type_="check")
    op.drop_constraint("ck_drivers_email", "drivers", type_="check")
    op.drop_constraint("ck_drivers_phone", "drivers", type_="check")
    for name in ("instruction_language", "email", "phone"):
        op.drop_column("drivers", name)
    for name in ("note_documents", "note_internal"):
        op.drop_column("locations", name)

    op.drop_constraint("ck_carriers_identity_source", "carriers", type_="check")
    op.create_check_constraint(
        "ck_carriers_identity_source",
        "carriers",
        "(type = 'own' AND name IS NULL AND business_id IS NULL AND country IS NULL)"
        " OR (type <> 'own' AND name IS NOT NULL AND country IS NOT NULL)",
    )
    op.drop_constraint("ck_carriers_vat_id", "carriers", type_="check")
    for name in ("note_documents", "note_internal", "vat_id"):
        op.drop_column("carriers", name)

    op.drop_table("contacts")
    op.drop_table("customer_references")
    for name in (
        "ck_customers_eori",
        "ck_customers_vat_id",
        "ck_customers_credit_limit",
        "ck_customers_payment_terms_days",
        "ck_customers_billing_postal_code_fi",
        "ck_customers_billing_country",
        "ck_customers_postal_code_fi",
    ):
        op.drop_constraint(name, "customers", type_="check")
    for name in (
        "note_documents",
        "note_internal",
        "credit_limit_cents",
        "payment_terms_days",
        "billing_country",
        "billing_city",
        "billing_postal_code",
        "billing_street",
        "city",
        "postal_code",
        "street",
        "eori",
        "vat_id",
    ):
        op.drop_column("customers", name)
