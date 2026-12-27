"""ORM models. Schema changes always go through a new Alembic revision."""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.session import Base
from domain.appointments import AppointmentChannel, AppointmentStatus
from domain.audit import AuditAction, AuditEntityType
from domain.carrier_rates import CarrierAgreement, CarrierMarker
from domain.departments import DepartmentSource
from domain.equipment import (
    LOAD_UNIT_ONLY_QUALIFICATIONS,
    BodyType,
    CouplingType,
    EquipmentQualificationType,
    EvaporatorPosition,
    LoadUnitType,
    ModelCode,
    Ownership,
    PowerSource,
    TruckType,
)
from domain.handling import (
    COUNTED_TYPES,
    HandlingEventType,
    HandlingSource,
)
from domain.holds import HoldCategory, HoldSource, HoldType
from domain.insurance import InsuranceType
from domain.job_states import LOCKED_STATES as LOCKED_JOB_STATES
from domain.job_states import JobStatus
from domain.km_types import DriveType
from domain.lines import (
    ADR_CLASSES,
    AdrAcceptance,
    DepartureStatus,
    LineMode,
    VesselType,
)
from domain.locations import (
    LEVELS_BY_SCHEME,
    STORAGE_LOCATION_TYPES,
    BorderCrossingStatus,
    LocationType,
    ParkingCertificationScheme,
    ParkingService,
    WashGrade,
    WashScope,
)
from domain.order_codes import ORDER_CODE_PATTERN
from domain.order_states import CONFIRMED_STATES, NO_CODE_STATES, OrderStatus
from domain.orders import (
    CURRENCY_PATTERN,
    TRANSPORT_CATEGORIES,
    UN_NUMBER_PATTERN,
    DangerousQuantityUnit,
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
)
from domain.parties import (
    EORI_PATTERN,
    LANGUAGE_PATTERN,
    VAT_ID_PATTERN,
    CarrierType,
    ContactRole,
    CustomerReferenceType,
    CustomerType,
    DriverEmployment,
)
from domain.qualifications import DriverQualificationType
from domain.responsibility import ResponsibilityEnd
from domain.restrictions import (
    ADR_TUNNEL_CATEGORIES,
    UNIT_BY_TYPE,
    Exemption,
    LimitUnit,
    LoadState,
    RestrictionType,
    SoloTractor,
    TollSystem,
    WeightBasis,
    WindowKind,
)
from domain.risks import DEMO_WAIT_NOTE, RISK_LEVELS, RiskSourceType, WaitDirection, WaitSourceType
from domain.routing import OnwardMode
from domain.time_types import TimeType
from domain.trip_codes import TRIP_CODE_PATTERN
from domain.trip_states import CODE_STATES as TRIP_CODE_STATES
from domain.trip_states import NO_CODE_STATES as TRIP_NO_CODE_STATES
from domain.trip_states import TripStatus
from domain.trip_vocabulary import (
    HandlingMode,
    KmSource,
    LegPurpose,
    NodeActivity,
    NodeType,
    NoticeChannel,
    OrderAction,
    RoundTripRole,
    RoundTripStatus,
    TravelMode,
)


def in_list(column: str, values: type[StrEnum]) -> str:
    """CHECK expression listing a domain enum's values, sorted like the migrations."""
    return f"{column} IN ({', '.join(f"'{v.value}'" for v in sorted(values, key=str))})"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _updated_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


def _archived_at() -> Mapped[datetime | None]:
    """D72: NULL = active; rows are archived, not deleted."""
    return mapped_column(DateTime(timezone=True))


def _fk(column: str, name: str) -> ForeignKey:
    """Register foreign keys never cascade (D72): deleting a referenced row is refused."""
    return ForeignKey(column, ondelete="RESTRICT", name=name)


_COUNTRY_CHECK = "country ~ '^[A-Z]{2}$'"


def _matches(column: str, pattern: str) -> str:
    """NULL or matching a domain pattern (D122, D123): the CHECK and the validator share it.

    Phone and email have no CHECK: their shape is checked in the domain and the API only.
    """
    return f"{column} IS NULL OR {column} ~ '{pattern}'"


def _not_blank(column: str) -> str:
    return f"{column} IS NULL OR btrim({column}) <> ''"


# Reference rows carry their official source (D84, D92).
_SOURCE_CHECKS = (
    "source_url ~ '^https://'",
    "checked_on >= DATE '2026-01-01'",
)


def _source_checks(table: str) -> tuple[CheckConstraint, CheckConstraint]:
    return (
        CheckConstraint(_SOURCE_CHECKS[0], name=f"ck_{table}_source_url"),
        CheckConstraint(_SOURCE_CHECKS[1], name=f"ck_{table}_checked_on"),
    )


def _sql_list(values: list[str] | tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in sorted(values))


class Department(Base):
    """A department of the company (D141): a maintained list. An order belongs to one; a choice
    and a filter, not a limit on who sees what. The name is data, not a translated text."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("name", name="uq_departments_name"),
        CheckConstraint("btrim(name) <> ''", name="ck_departments_name_not_blank"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(100))
    # The order in the lists; equal values by name.
    sort_order: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        CheckConstraint("role IN ('admin', 'planner', 'viewer')", name="ck_users_role"),
        CheckConstraint("theme IN ('business-light', 'control-dark')", name="ck_users_theme"),
        CheckConstraint("language IN ('en', 'fi')", name="ck_users_language"),
        Index("ix_users_department_id", "department_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(String(320))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # UI preferences (D49); NULL = default. Allowed values: domain/preferences.py.
    theme: Mapped[str | None] = mapped_column(String(20))
    language: Mapped[str | None] = mapped_column(String(5))
    # D141: the user's own department, suggested on orders whose orderer has no default.
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("departments.id", "fk_users_department_id")
    )


class AuthSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE", name="fk_sessions_user_id")
    )
    # SHA-256 hex digest of the cookie token. The token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Absolute maximum lifetime; the sliding idle timeout is checked against last_seen_at.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(200))
    ip: Mapped[str | None] = mapped_column(String(45))


class Customer(Base):
    """Customers and the own company (2B-1).

    At most one row (database); exactly one is ensured by the seed and later the service layer.
    """

    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("name", name="uq_customers_name"),
        CheckConstraint(in_list("type", CustomerType), name="ck_customers_type"),
        CheckConstraint(_COUNTRY_CHECK, name="ck_customers_country"),
        CheckConstraint("btrim(name) <> ''", name="ck_customers_name_not_blank"),
        # D122: visiting and billing address; a Finnish postal code has five digits.
        CheckConstraint(
            "country <> 'FI' OR postal_code IS NULL OR postal_code ~ '^[0-9]{5}$'",
            name="ck_customers_postal_code_fi",
        ),
        CheckConstraint(
            "billing_country IS NULL OR billing_country ~ '^[A-Z]{2}$'",
            name="ck_customers_billing_country",
        ),
        CheckConstraint(
            "billing_country IS DISTINCT FROM 'FI' OR billing_postal_code IS NULL"
            " OR billing_postal_code ~ '^[0-9]{5}$'",
            name="ck_customers_billing_postal_code_fi",
        ),
        CheckConstraint(
            "payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365",
            name="ck_customers_payment_terms_days",
        ),
        CheckConstraint(
            "credit_limit_cents IS NULL OR credit_limit_cents >= 0",
            name="ck_customers_credit_limit",
        ),
        CheckConstraint(_matches("vat_id", VAT_ID_PATTERN), name="ck_customers_vat_id"),
        CheckConstraint(_matches("eori", EORI_PATTERN), name="ck_customers_eori"),
        CheckConstraint(
            in_list("default_delivery_time_type", TimeType),
            name="ck_customers_default_delivery_time_type",
        ),
        CheckConstraint(
            "invoice_customer_id IS NULL OR (invoice_customer_id <> id AND type <> 'own_company')",
            name="ck_customers_invoice_customer",
        ),
        Index("ix_customers_default_department_id", "default_department_id"),
        Index("ix_customers_invoice_customer_id", "invoice_customer_id"),
        # At most one own company: a unique index over the rows of that type only.
        Index(
            "uq_customers_one_own_company",
            "type",
            unique=True,
            postgresql_where=text("type = 'own_company'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20), server_default=CustomerType.CUSTOMER.value)
    # Invented identifier in demo data (never a real business ID).
    business_id: Mapped[str | None] = mapped_column(String(40))
    country: Mapped[str] = mapped_column(String(2))
    # D59: pallet exchange agreed per customer, off by default.
    pallet_exchange_agreed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D122: national business ID above, VAT ID and EORI (D48) here; invented in demo data.
    vat_id: Mapped[str | None] = mapped_column(String(15))
    eori: Mapped[str | None] = mapped_column(String(17))
    # Visiting address (street invented in demo data, D68); the country is `country`.
    street: Mapped[str | None] = mapped_column(String(200))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(100))
    # Billing address; all empty = the visiting address.
    billing_street: Mapped[str | None] = mapped_column(String(200))
    billing_postal_code: Mapped[str | None] = mapped_column(String(20))
    billing_city: Mapped[str | None] = mapped_column(String(100))
    billing_country: Mapped[str | None] = mapped_column(String(2))
    # NULL = the company default (a setting); 0 = due immediately.
    payment_terms_days: Mapped[int | None] = mapped_column(SmallInteger)
    # NULL = no limit. The available credit is derived (domain.credit), never stored.
    credit_limit_cents: Mapped[int | None] = mapped_column(BigInteger)
    # D121: internal note and a note printed on documents.
    note_internal: Mapped[str | None] = mapped_column(Text)
    note_documents: Mapped[str | None] = mapped_column(Text)
    # D80: the delivery time type that new orders of this customer start with; NULL = none.
    default_delivery_time_type: Mapped[str | None] = mapped_column(String(20))
    # D130 (T60): every order of this customer needs a PO number to be confirmed.
    po_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D138: the customer wants its own reference on every order (a warning at confirmation).
    customer_reference_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D130 (T11): an occasional customer, not a regular one.
    is_occasional: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D141: the department new orders of this customer are suggested.
    default_department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("departments.id", "fk_customers_default_department_id")
    )
    # D142: the company this customer's freight is invoiced to (e.g. the group's parent); NULL =
    # the customer itself. One step only: the company's own reference is not followed.
    invoice_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_customers_invoice_customer_id")
    )
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Location(Base):
    """Physical places (D13): customer sites, terminals, ports, depots, workshops and so on."""

    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint("name", name="uq_locations_name"),
        # Target of the composite foreign keys that tie a detail row to one location type (D92).
        UniqueConstraint("id", "type", name="uq_locations_id_type"),
        CheckConstraint(in_list("type", LocationType), name="ck_locations_type"),
        CheckConstraint(_COUNTRY_CHECK, name="ck_locations_country"),
        CheckConstraint("btrim(name) <> ''", name="ck_locations_name_not_blank"),
        CheckConstraint(
            "type <> 'customer_site' OR customer_id IS NOT NULL",
            name="ck_locations_customer_site_has_customer",
        ),
        CheckConstraint(
            "country <> 'FI' OR postal_code IS NULL OR postal_code ~ '^[0-9]{5}$'",
            name="ck_locations_postal_code_fi",
        ),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)", name="ck_locations_coordinates_pair"
        ),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_locations_coordinates_range",
        ),
        CheckConstraint(
            "max_vehicle_length_m IS NULL OR max_vehicle_length_m > 0",
            name="ck_locations_max_vehicle_length",
        ),
        CheckConstraint(
            "opening_hours IS NULL OR jsonb_typeof(opening_hours) = 'object'",
            name="ck_locations_opening_hours_object",
        ),
        # Terminal fields: required for terminals (D33, D103: zero docks allowed), forbidden for
        # every other type.
        CheckConstraint(
            "(type = 'terminal' AND loading_docks IS NOT NULL AND loading_docks >= 0"
            " AND cold_storage IS NOT NULL"
            " AND (reefer_plug_count IS NULL OR reefer_plug_count >= 0)"
            " AND (cold_storage OR (temperature_min IS NULL AND temperature_max IS NULL))"
            " AND (temperature_min IS NULL OR temperature_max IS NULL"
            " OR temperature_min <= temperature_max))"
            " OR (type <> 'terminal' AND loading_docks IS NULL AND cold_storage IS NULL"
            " AND temperature_min IS NULL AND temperature_max IS NULL"
            " AND reefer_plug_count IS NULL)",
            name="ck_locations_terminal_fields",
        ),
        CheckConstraint(
            "parent_location_id IS NULL OR parent_location_id <> id",
            name="ck_locations_parent_not_self",
        ),
        CheckConstraint(
            "type = 'customer_site' OR has_loading_dock IS NULL",
            name="ck_locations_loading_dock_customer_site_only",
        ),
        # Forklift: customer sites (D93) and terminals (D106); tail lift need: customer sites;
        # mobile loading ramp: terminals (D106).
        CheckConstraint(
            "type IN ('customer_site', 'terminal') OR forklift_available IS NULL",
            name="ck_locations_forklift_site_or_terminal",
        ),
        CheckConstraint(
            "type = 'customer_site' OR tail_lift_required IS NULL",
            name="ck_locations_tail_lift_customer_site_only",
        ),
        CheckConstraint(_not_blank("nickname"), name="ck_locations_nickname_not_blank"),
        CheckConstraint(
            "type = 'terminal' OR mobile_ramp_available IS NULL",
            name="ck_locations_mobile_ramp_terminal_only",
        ),
        CheckConstraint(
            "NOT (has_loading_dock AND tail_lift_required)",
            name="ck_locations_dock_needs_no_tail_lift",
        ),
        Index("ix_locations_type", "type"),
        Index("ix_locations_parent_location_id", "parent_location_id"),
        Index("ix_locations_customer_id", "customer_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    type: Mapped[str] = mapped_column(String(20))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_locations_customer_id")
    )
    # Optional area this place belongs to, e.g. a port terminal under its port area.
    parent_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_locations_parent_location_id")
    )
    name: Mapped[str] = mapped_column(String(200))
    # Free text; demo data uses invented addresses only.
    address: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(2))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    # IANA name; validated in domain.locations.validate_timezone (not expressible as a CHECK).
    timezone: Mapped[str] = mapped_column(String(64))
    # Weekly opening hours in local time; shape in domain.locations.validate_opening_hours.
    opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # D145: what drivers call the place; shown together with its address.
    nickname: Mapped[str | None] = mapped_column(String(100))
    booking_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D138: the place asks for a loading (pickup) or unloading (delivery) reference.
    requires_pickup_reference: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    requires_delivery_reference: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D121: internal note and a note printed on documents.
    note_internal: Mapped[str | None] = mapped_column(Text)
    note_documents: Mapped[str | None] = mapped_column(Text)
    max_vehicle_length_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    side_loading_possible: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Terminal fields (type = 'terminal' only).
    loading_docks: Mapped[int | None] = mapped_column(Integer)
    cold_storage: Mapped[bool | None] = mapped_column(Boolean)
    temperature_min: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    temperature_max: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    reefer_plug_count: Mapped[int | None] = mapped_column(Integer)
    # Customer sites only: does the site have a loading dock? NULL = unknown.
    has_loading_dock: Mapped[bool | None] = mapped_column(Boolean)
    # Forklift on site: customer sites (D93) and terminals (D106; side unloading needs one).
    forklift_available: Mapped[bool | None] = mapped_column(Boolean)
    # Customer sites only (D93): unloading needs a tail lift.
    tail_lift_required: Mapped[bool | None] = mapped_column(Boolean)
    # Terminals only (D106): a mobile loading ramp lets a rear-unloaded load unit be handled
    # without a fixed dock. NULL = unknown (Plan Check: OPEN).
    mobile_ramp_available: Mapped[bool | None] = mapped_column(Boolean)
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


def _location_type_fk(column: str, table: str, location_type: LocationType) -> tuple[Any, ...]:
    """Ties a detail column to a location of one type: (column, type) -> locations(id, type).

    The type column is fixed by a CHECK, so changing the location's type is refused while the
    detail row exists (D92), the same way as road_restriction_windows (D85).
    """
    type_column = f"{column.removesuffix('_id')}_type"
    return (
        ForeignKeyConstraint(
            [column, type_column],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name=f"fk_{table}_{column}",
        ),
        CheckConstraint(
            f"{type_column} = '{location_type.value}'", name=f"ck_{table}_{type_column}"
        ),
    )


def _location_type_column(location_type: LocationType) -> Mapped[str]:
    return mapped_column(
        String(20), server_default=text(f"'{location_type.value}'"), default=location_type.value
    )


class ParkingDetails(Base):
    """Secure truck parking (2B-3b, D92): one row per location of type parking.

    Opening hours and the booking requirement are the location's own fields; certificates are
    periods in parking_certifications.
    """

    __tablename__ = "parking_details"
    __table_args__ = (
        *_location_type_fk("location_id", "parking_details", LocationType.PARKING),
        CheckConstraint("spaces IS NULL OR spaces >= 1", name="ck_parking_details_spaces"),
        CheckConstraint(
            "(night_price_cents IS NULL) = (price_currency IS NULL)"
            " AND (night_price_cents IS NULL OR night_price_cents >= 0)"
            " AND (price_currency IS NULL OR price_currency ~ '^[A-Z]{3}$')",
            name="ck_parking_details_night_price",
        ),
        CheckConstraint(
            "reefer_plug_count IS NULL OR reefer_plug_count >= 0",
            name="ck_parking_details_reefer_plug_count",
        ),
        CheckConstraint(
            f"services <@ ARRAY[{_sql_list([s.value for s in ParkingService])}]::varchar[]",
            name="ck_parking_details_services",
        ),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    location_type: Mapped[str] = _location_type_column(LocationType.PARKING)
    # Truck spaces; NULL = not recorded.
    spaces: Mapped[int | None] = mapped_column(Integer)
    # Price of one night for a truck (D28: cents) in its own currency (prices abroad are often
    # not in euros; conversion comes with the currency tables in 2B-3d).
    night_price_cents: Mapped[int | None] = mapped_column(Integer)
    price_currency: Mapped[str | None] = mapped_column(String(3))
    # Electric hook-ups for reefer units (thermo trailers); NULL = not recorded.
    reefer_plug_count: Mapped[int | None] = mapped_column(Integer)
    # A trailer may be left here without its tractor, e.g. for a tractor swap or a drop before a
    # delivery slot (D18, D82, D93); NULL = not recorded.
    trailer_drop_allowed: Mapped[bool | None] = mapped_column(Boolean)
    # A space can be booked in advance (locations.booking_required: a booking is required).
    # "Required implies possible" spans two tables, so only the service layer checks it
    # (domain.locations.validate_parking_details).
    booking_possible: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Vehicles carrying dangerous goods may park here; NULL = not recorded.
    adr_vehicles_allowed: Mapped[bool | None] = mapped_column(Boolean)
    services: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=text("'{}'::varchar[]"), default=list
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ParkingCertification(Base):
    """A certificate of a parking area for one validity period (D67, D92).

    An area may hold both schemes at once; periods of one scheme never overlap.
    """

    __tablename__ = "parking_certifications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id"],
            ["parking_details.location_id"],
            ondelete="RESTRICT",
            name="fk_parking_certifications_location_id",
        ),
        CheckConstraint(
            in_list("scheme", ParkingCertificationScheme),
            name="ck_parking_certifications_scheme",
        ),
        # Built from domain.locations.LEVELS_BY_SCHEME.
        CheckConstraint(
            " OR ".join(
                f"(scheme = '{scheme.value}' AND level IN ({_sql_list([v.value for v in levels])}))"
                for scheme, levels in sorted(LEVELS_BY_SCHEME.items())
            ),
            name="ck_parking_certifications_level",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until",
            name="ck_parking_certifications_period",
        ),
        ExcludeConstraint(
            ("location_id", "="),
            ("scheme", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_parking_certifications_no_overlap",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    scheme: Mapped[str] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(20))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = end not recorded
    document_ref: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class TrailerStorageRule(Base):
    """Trailer storage terms of a port or rail terminal for one validity period (D27, D83, D93).

    Recorded per port area or terminal (v1: not per shipping line, direction or load state); a
    quay (child location) uses its own rule on the days it has one, otherwise its parent's
    (domain.locations.storage_rule_for). Free days count in the place's local time zone. The fee
    is calculated in phase 6.
    """

    __tablename__ = "trailer_storage_rules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id", "location_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_trailer_storage_rules_location_id",
        ),
        CheckConstraint(
            f"location_type IN ({_sql_list([t.value for t in STORAGE_LOCATION_TYPES])})",
            name="ck_trailer_storage_rules_location_type",
        ),
        CheckConstraint("free_days >= 0", name="ck_trailer_storage_rules_free_days"),
        CheckConstraint(
            "daily_fee_cents >= 0 AND currency ~ '^[A-Z]{3}$'",
            name="ck_trailer_storage_rules_daily_fee",
        ),
        CheckConstraint(
            "reefer_plug_daily_fee_cents IS NULL"
            " OR (reefer_plug_available AND reefer_plug_daily_fee_cents >= 0)",
            name="ck_trailer_storage_rules_reefer_plug_fee",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until",
            name="ck_trailer_storage_rules_period",
        ),
        ExcludeConstraint(
            ("location_id", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_trailer_storage_rules_no_overlap",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # port or rail_terminal; copied from the location and kept in step by the foreign key.
    location_type: Mapped[str] = mapped_column(String(20))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    # Free days: the arrival (gate-in or discharge) day and the following calendar days (D83).
    free_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("3"), default=3)
    # Fee for every started day after the free days (D28: cents, in its own currency).
    daily_fee_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    # D27: reefer units can be plugged in; optional fee per started day.
    reefer_plug_available: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reefer_plug_daily_fee_cents: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class WashDetails(Base):
    """Wash place (D56, D93): one row per location of type wash.

    The cleaning document itself is an event of the load unit at the wash Node (2C).
    """

    __tablename__ = "wash_details"
    __table_args__ = (
        *_location_type_fk("location_id", "wash_details", LocationType.WASH),
        CheckConstraint(
            "cardinality(scopes) >= 1 AND scopes <@"
            f" ARRAY[{_sql_list([v.value for v in WashScope])}]::varchar[]"
            f" AND grades <@ ARRAY[{_sql_list([v.value for v in WashGrade])}]::varchar[]",
            name="ck_wash_details_values",
        ),
        # Grades describe interior cleaning: present exactly when the interior is washed.
        CheckConstraint(
            "('interior' = ANY(scopes)) = (cardinality(grades) >= 1)",
            name="ck_wash_details_grades_need_interior",
        ),
        CheckConstraint(
            "(NOT issues_cleaning_document OR 'interior' = ANY(scopes))"
            " AND (NOT issues_ecd OR (issues_cleaning_document"
            " AND grades && ARRAY['bulk', 'tank']::varchar[]))",
            name="ck_wash_details_documents",
        ),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    location_type: Mapped[str] = _location_type_column(LocationType.WASH)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    grades: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=text("'{}'::varchar[]"), default=list
    )
    # Issues a cleaning certificate after an interior wash.
    issues_cleaning_document: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Issues the European Cleaning Document (tank and bulk cleaning, grade tank or bulk).
    issues_ecd: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class BorderCrossingDetails(Base):
    """Road border crossing (2B-3b, D92): one row per location of type border_crossing.

    The location lies in its own country; other_country is the country across the border.
    Whether the border is a customs border comes from customs_areas (D48, 2B-3c), not from here.
    Open, closed or restricted is history in border_crossing_status_periods (D67).
    """

    __tablename__ = "border_crossing_details"
    __table_args__ = (
        *_location_type_fk("location_id", "border_crossing_details", LocationType.BORDER_CROSSING),
        *_location_type_fk(
            "customs_office_id", "border_crossing_details", LocationType.CUSTOMS_OFFICE
        ),
        *_location_type_fk(
            "other_customs_office_id", "border_crossing_details", LocationType.CUSTOMS_OFFICE
        ),
        CheckConstraint(
            "other_country ~ '^[A-Z]{2}$'", name="ck_border_crossing_details_other_country"
        ),
        CheckConstraint(
            "typical_wait_minutes IS NULL OR typical_wait_minutes >= 0",
            name="ck_border_crossing_details_typical_wait",
        ),
        CheckConstraint(
            "(customs_office_id IS NULL) = (customs_office_type IS NULL)"
            " AND (other_customs_office_id IS NULL) = (other_customs_office_type IS NULL)",
            name="ck_border_crossing_details_customs_office_pairs",
        ),
        CheckConstraint(
            "customs_office_id IS NULL OR other_customs_office_id IS NULL"
            " OR customs_office_id <> other_customs_office_id",
            name="ck_border_crossing_details_customs_offices_differ",
        ),
        Index("ix_border_crossing_details_customs_office_id", "customs_office_id"),
        Index("ix_border_crossing_details_other_customs_office_id", "other_customs_office_id"),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    location_type: Mapped[str] = _location_type_column(LocationType.BORDER_CROSSING)
    # Checked against the location's country in domain.locations.validate_border_crossing.
    other_country: Mapped[str] = mapped_column(String(2))
    # Customs offices of this side and of the other side (D48), both optional.
    customs_office_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    customs_office_type: Mapped[str | None] = mapped_column(String(20))
    other_customs_office_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    other_customs_office_type: Mapped[str | None] = mapped_column(String(20))
    # Limits on heavy traffic (weight, hours) go in the note.
    heavy_traffic_allowed: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # A planning setting, not a measurement; live waiting times come later as an integration.
    typical_wait_minutes: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class BorderCrossingStatusPeriod(Base):
    """Open, closed or restricted over [starts_at, ends_at) (D67, D92).

    Times, not days: a border may close in the evening. A change is a new row, so history is
    kept. No row for a moment = status not recorded. Every row has its official source.
    """

    __tablename__ = "border_crossing_status_periods"
    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id"],
            ["border_crossing_details.location_id"],
            ondelete="RESTRICT",
            name="fk_border_crossing_status_periods_location_id",
        ),
        CheckConstraint(
            in_list("status", BorderCrossingStatus),
            name="ck_border_crossing_status_periods_status",
        ),
        CheckConstraint(
            "ends_at IS NULL OR starts_at < ends_at",
            name="ck_border_crossing_status_periods_period",
        ),
        ExcludeConstraint(
            ("location_id", "="),
            (text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            using="gist",
            name="ex_border_crossing_status_periods_no_overlap",
        ),
        *_source_checks("border_crossing_status_periods"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(10))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # NULL = open-ended
    note: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Carrier(Base):
    """A carrier: the own one or a subcontractor.

    D73: the own carrier (type 'own') links to the own company's customer row and has no name,
    business ID or country of its own; they are read from that row (one source of truth, see
    domain.parties.carrier_display_name). A subcontractor has them here and no link.
    """

    __tablename__ = "carriers"
    __table_args__ = (
        UniqueConstraint("name", name="uq_carriers_name"),
        CheckConstraint(in_list("type", CarrierType), name="ck_carriers_type"),
        CheckConstraint(_COUNTRY_CHECK, name="ck_carriers_country"),
        CheckConstraint("btrim(name) <> ''", name="ck_carriers_name_not_blank"),
        # D73: type 'own' <=> linked to a customer row. That the row is the own company is checked
        # in domain.parties.validate_carrier_customer_link (spans two tables).
        CheckConstraint("(type = 'own') = (customer_id IS NOT NULL)", name="ck_carriers_own_link"),
        CheckConstraint(
            "(type = 'own' AND name IS NULL AND business_id IS NULL AND vat_id IS NULL"
            " AND country IS NULL)"
            " OR (type <> 'own' AND name IS NOT NULL AND country IS NOT NULL)",
            name="ck_carriers_identity_source",
        ),
        # D98: own / contract / spot marker; the own carrier has no agreement, subcontractors one.
        CheckConstraint(
            f"agreement IS NULL OR {in_list('agreement', CarrierAgreement)}",
            name="ck_carriers_agreement",
        ),
        CheckConstraint(
            "(type = 'own') = (agreement IS NULL)", name="ck_carriers_agreement_by_type"
        ),
        CheckConstraint(_matches("vat_id", VAT_ID_PATTERN), name="ck_carriers_vat_id"),
        Index("ix_carriers_customer_id", "customer_id"),
        # At most one own carrier, like the own company in customers.
        Index(
            "uq_carriers_one_own",
            "type",
            unique=True,
            postgresql_where=text("type = 'own'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_carriers_customer_id")
    )
    # name, country, business_id and vat_id: subcontractors only (own carrier: from the customer
    # row, D73, D122, D125).
    name: Mapped[str | None] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(2))
    business_id: Mapped[str | None] = mapped_column(String(40))
    vat_id: Mapped[str | None] = mapped_column(String(15))
    # Dates (not timestamps): a licence is valid through the whole last day. Insurances are
    # periods in carrier_insurances (D125).
    transport_licence_valid_until: Mapped[date | None] = mapped_column(Date)
    # D98: contract or spot for a subcontractor, NULL for the own carrier.
    agreement: Mapped[str | None] = mapped_column(String(10))
    # D121: internal note and a note printed on documents.
    note_internal: Mapped[str | None] = mapped_column(Text)
    note_documents: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class CarrierRate(Base):
    """A carrier's domestic km price and minimum charge per Job in a validity period (D98, D67).

    Both ends inclusive, valid_until NULL = open-ended; periods of one carrier never overlap.
    Money as integers (D28): km price `*_e4` per km, minimum `*_cents`; see domain.carrier_rates.
    """

    __tablename__ = "carrier_rates"
    __table_args__ = (
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_carrier_rates_period"
        ),
        CheckConstraint(
            "km_price_e4 >= 0 AND minimum_charge_cents >= 0", name="ck_carrier_rates_amounts"
        ),
        CheckConstraint("currency = 'EUR'", name="ck_carrier_rates_currency"),
        ExcludeConstraint(
            ("carrier_id", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_carrier_rates_no_overlap",
        ),
        Index("ix_carrier_rates_carrier_id", "carrier_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_carrier_rates_carrier_id")
    )
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = open-ended
    km_price_e4: Mapped[int] = mapped_column(Integer)
    minimum_charge_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), server_default=text("'EUR'"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Driver(Base):
    """A driver (R6). Unnamed subcontractor work has no driver row (D20)."""

    __tablename__ = "drivers"
    __table_args__ = (
        UniqueConstraint("carrier_id", "name", name="uq_drivers_carrier_id_name"),
        CheckConstraint(in_list("employment", DriverEmployment), name="ck_drivers_employment"),
        CheckConstraint("btrim(name) <> ''", name="ck_drivers_name_not_blank"),
        CheckConstraint(
            _matches("instruction_language", LANGUAGE_PATTERN),
            name="ck_drivers_instruction_language",
        ),
        Index("ix_drivers_home_location_id", "home_location_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_drivers_carrier_id")
    )
    name: Mapped[str] = mapped_column(String(200))
    # Where the driver returns to and takes weekly rest (R6).
    home_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_drivers_home_location_id")
    )
    employment: Mapped[str] = mapped_column(String(20))
    # D123: personal data (anonymised after archiving in phase 8); invented in demo data.
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(254))
    # Language of the driver instructions (D99, I7); NULL = the user interface default.
    instruction_language: Mapped[str | None] = mapped_column(String(2))
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class DriverQualification(Base):
    """Driver qualification period (D67). Vehicle eligibility: own table in 2B-2."""

    __tablename__ = "driver_qualifications"
    __table_args__ = (
        CheckConstraint("valid_from <= valid_until", name="ck_driver_qualifications_period"),
        # History (D67): periods of one driver and type never overlap (both ends inclusive).
        # Needs the btree_gist extension for = on uuid and varchar inside a gist index.
        ExcludeConstraint(
            ("driver_id", "="),
            ("type", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_driver_qualifications_no_overlap",
        ),
        Index("ix_driver_qualifications_driver_id", "driver_id"),
        CheckConstraint(
            in_list("type", DriverQualificationType), name="ck_driver_qualifications_type"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    driver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("drivers.id", "fk_driver_qualifications_driver_id")
    )
    type: Mapped[str] = mapped_column(String(30))
    # Validity period, both ends inclusive. A renewal is a new row, so the history is kept.
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    document_ref: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Customer profile, contacts and carrier insurances (2B supplement, D122, D123, D125).


class CustomerReference(Base):
    """An identifier of a customer in another system (D122), e.g. our supplier number there."""

    __tablename__ = "customer_references"
    __table_args__ = (
        UniqueConstraint(
            "customer_id", "type", "value", name="uq_customer_references_customer_type_value"
        ),
        CheckConstraint(in_list("type", CustomerReferenceType), name="ck_customer_references_type"),
        CheckConstraint("btrim(value) <> ''", name="ck_customer_references_value_not_blank"),
        Index("ix_customer_references_customer_id", "customer_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_customer_references_customer_id")
    )
    type: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Contact(Base):
    """A contact person of a customer, a carrier or a location (D123).

    Exactly one subject (CHECK, like equipment_qualifications). At most one primary contact per
    subject and role among the rows that are not archived. Personal data: invented in demo data
    (`*.example.com`), kept out of the change log (D150) and anonymised after archiving in phase 8.
    Drivers are not contacts.
    """

    __tablename__ = "contacts"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(customer_id, carrier_id, location_id) = 1",
            name="ck_contacts_one_subject",
        ),
        CheckConstraint(in_list("role", ContactRole), name="ck_contacts_role"),
        CheckConstraint("btrim(name) <> ''", name="ck_contacts_name_not_blank"),
        CheckConstraint(_not_blank("title"), name="ck_contacts_title_not_blank"),
        CheckConstraint(_matches("language", LANGUAGE_PATTERN), name="ck_contacts_language"),
        # One primary per subject and role. The subject is spread over three columns; the CHECK
        # above makes exactly one non-null, so coalesce() yields a single key.
        Index(
            "uq_contacts_one_primary",
            text("coalesce(customer_id, carrier_id, location_id)"),
            "role",
            unique=True,
            postgresql_where=text("is_primary AND archived_at IS NULL"),
        ),
        Index("ix_contacts_customer_id", "customer_id"),
        Index("ix_contacts_carrier_id", "carrier_id"),
        Index("ix_contacts_location_id", "location_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_contacts_customer_id")
    )
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_contacts_carrier_id")
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_contacts_location_id")
    )
    name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str | None] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(254))
    # Language of messages to this person (ISO 639-1); NULL = not known.
    language: Mapped[str | None] = mapped_column(String(2))
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class CarrierInsurance(Base):
    """A carrier's insurance in a validity period (D125, D67); Plan Check in domain.insurance.

    Both ends inclusive; periods of one carrier and type never overlap. Replaces the former
    column carriers.liability_insurance_valid_until (moved to liability rows by the migration).
    Insurer and policy number are invented in demo data. The certificate (`document_id`) is added
    in 2C-3, when `documents` exists.
    """

    __tablename__ = "carrier_insurances"
    __table_args__ = (
        CheckConstraint(in_list("type", InsuranceType), name="ck_carrier_insurances_type"),
        CheckConstraint("valid_from <= valid_until", name="ck_carrier_insurances_period"),
        CheckConstraint(
            "(limit_cents IS NULL) = (currency IS NULL)",
            name="ck_carrier_insurances_limit_currency",
        ),
        CheckConstraint(
            "limit_cents IS NULL OR limit_cents > 0", name="ck_carrier_insurances_limit"
        ),
        CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="ck_carrier_insurances_currency"
        ),
        CheckConstraint(_not_blank("insurer"), name="ck_carrier_insurances_insurer_not_blank"),
        CheckConstraint(
            _not_blank("policy_number"), name="ck_carrier_insurances_policy_number_not_blank"
        ),
        ExcludeConstraint(
            ("carrier_id", "="),
            ("type", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_carrier_insurances_no_overlap",
        ),
        Index("ix_carrier_insurances_carrier_id", "carrier_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_carrier_insurances_carrier_id")
    )
    type: Mapped[str] = mapped_column(String(20))
    insurer: Mapped[str | None] = mapped_column(String(200))
    policy_number: Mapped[str | None] = mapped_column(String(100))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    limit_cents: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Fleet (2B-2). Every foreign key is RESTRICT (D72); registrations are invented in demo data.

_VEHICLE_CHECKS = (
    "length_m > 0 AND kerb_weight_kg > 0 AND max_gross_weight_kg >= kerb_weight_kg AND axles >= 1"
)
LOAD_UNIT_ONLY_TYPES_SQL = ", ".join(f"'{t.value}'" for t in sorted(LOAD_UNIT_ONLY_QUALIFICATIONS))


class Truck(Base):
    """Tractor unit or rigid truck (D39). A rigid truck's body is a `load_units` row (D60)."""

    __tablename__ = "trucks"
    __table_args__ = (
        UniqueConstraint("registration", name="uq_trucks_registration"),
        CheckConstraint(in_list("type", TruckType), name="ck_trucks_type"),
        CheckConstraint("btrim(registration) <> ''", name="ck_trucks_registration_not_blank"),
        CheckConstraint(_VEHICLE_CHECKS, name="ck_trucks_dimensions"),
        # Fifth wheel and drawbar hitch are allowed on both types (D104: special trucks); the
        # fifth wheel sits within the truck's length.
        CheckConstraint(
            "fifth_wheel_from_front_m IS NULL"
            " OR (fifth_wheel_from_front_m > 0 AND fifth_wheel_from_front_m <= length_m)",
            name="ck_trucks_fifth_wheel",
        ),
        CheckConstraint(
            "max_combination_weight_kg IS NULL OR max_combination_weight_kg >= max_gross_weight_kg",
            name="ck_trucks_max_combination_weight",
        ),
        Index("ix_trucks_carrier_id", "carrier_id"),
        Index("ix_trucks_home_location_id", "home_location_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_trucks_carrier_id")
    )
    registration: Mapped[str] = mapped_column(String(30))
    type: Mapped[str] = mapped_column(String(20))
    length_m: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    kerb_weight_kg: Mapped[int] = mapped_column(Integer)
    max_gross_weight_kg: Mapped[int] = mapped_column(Integer)
    axles: Mapped[int] = mapped_column(Integer)
    # Distance from the front of the truck to the fifth wheel (tractors); used for combination
    # length (a semi-trailer's front part lies over the tractor).
    fifth_wheel_from_front_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Low fifth wheel: needed to pull a mega trailer (compatibility).
    low_fifth_wheel: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Rigid trucks: towing device for a dolly or a full / centre-axle trailer.
    drawbar_hitch: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # The truck's own limit for a whole combination; NULL = not recorded.
    max_combination_weight_kg: Mapped[int | None] = mapped_column(Integer)
    # Base location (where the truck normally starts and returns); NULL = none.
    home_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_trucks_home_location_id")
    )
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Dolly(Base):
    """Converter dolly (D61): equipment without a load unit, coupled to a leg.

    `length_m` runs from the drawbar eye to the dolly's fifth wheel (see domain.combinations).
    """

    __tablename__ = "dollies"
    __table_args__ = (
        UniqueConstraint("registration", name="uq_dollies_registration"),
        CheckConstraint("btrim(registration) <> ''", name="ck_dollies_registration_not_blank"),
        CheckConstraint(_VEHICLE_CHECKS, name="ck_dollies_dimensions"),
        Index("ix_dollies_carrier_id", "carrier_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_dollies_carrier_id")
    )
    registration: Mapped[str] = mapped_column(String(30))
    length_m: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    kerb_weight_kg: Mapped[int] = mapped_column(Integer)
    max_gross_weight_kg: Mapped[int] = mapped_column(Integer)
    axles: Mapped[int] = mapped_column(Integer)
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LoadUnit(Base):
    """Load unit (D60): a trailer or the fixed body of a rigid truck. Trips follow load units.

    A fixed body takes length, weights and axles from its truck (stored only there); a trailer
    has them here. ATP class and inspections are periods in equipment_qualifications (D67).
    """

    __tablename__ = "load_units"
    __table_args__ = (
        UniqueConstraint("registration", name="uq_load_units_registration"),
        # One fixed body per truck (NULL for trailers does not collide).
        UniqueConstraint("truck_id", name="uq_load_units_truck_id"),
        CheckConstraint(in_list("type", LoadUnitType), name="ck_load_units_type"),
        CheckConstraint(in_list("body_type", BodyType), name="ck_load_units_body_type"),
        CheckConstraint(in_list("ownership", Ownership), name="ck_load_units_ownership"),
        CheckConstraint(in_list("coupling_type", CouplingType), name="ck_load_units_coupling_type"),
        CheckConstraint(in_list("model_code", ModelCode), name="ck_load_units_model_code"),
        # D75: the thermo codes FB, FD, FS go with reefer bodies and the others do not. The code
        # does not decide any feature, except that FS (Thermo Side) has side doors.
        CheckConstraint(
            "model_code IS NULL OR ((model_code IN ('FB', 'FD', 'FS')) = (body_type = 'reefer'))",
            name="ck_load_units_model_code_body",
        ),
        CheckConstraint(
            "model_code IS DISTINCT FROM 'FS' OR side_doors", name="ck_load_units_fs_side_doors"
        ),
        # D76: only FD has a partition, and every FD has one.
        CheckConstraint(
            "partition = coalesce(model_code = 'FD', false)", name="ck_load_units_partition_fd"
        ),
        # D76: partition values (only used when partition is true).
        CheckConstraint(
            "partition_thickness_mm > 0 AND partition_step_pallet_rows >= 1"
            " AND min_pallets_front >= 0 AND min_pallets_rear >= 0"
            " AND (partition_max_rear_share IS NULL"
            " OR (partition AND partition_max_rear_share > 0 AND partition_max_rear_share <= 1))",
            name="ck_load_units_partition_values",
        ),
        # A trailer has a coupling type; a fixed body has none (it is part of its truck).
        CheckConstraint(
            "(type = 'fixed_body') = (coupling_type IS NULL)", name="ck_load_units_coupling_link"
        ),
        # D113 (replaces D25): any coupling may have a tail lift; its capacity only with one (D111).
        CheckConstraint(
            "tail_lift_capacity_kg IS NULL OR (tail_lift AND tail_lift_capacity_kg > 0)",
            name="ck_load_units_tail_lift_capacity",
        ),
        # Kingpin position: semi-trailers only, inside the outer length.
        CheckConstraint(
            "kingpin_from_front_m IS NULL OR (coupling_type IS NOT DISTINCT FROM 'semi_trailer'"
            " AND kingpin_from_front_m > 0 AND kingpin_from_front_m < external_length_m)",
            name="ck_load_units_kingpin",
        ),
        CheckConstraint(
            "(external_height_m IS NULL OR external_height_m > 0)"
            " AND (external_width_m IS NULL OR external_width_m > 0)",
            name="ck_load_units_external_size",
        ),
        # The body of a rigid truck is not lifted onto a train on its own (D63).
        CheckConstraint(
            "type <> 'fixed_body' OR NOT rail_craneable", name="ck_load_units_fixed_body_no_rail"
        ),
        CheckConstraint("btrim(registration) <> ''", name="ck_load_units_registration_not_blank"),
        CheckConstraint(
            "(type = 'fixed_body') = (truck_id IS NOT NULL)", name="ck_load_units_truck_link"
        ),
        # Trailer: the vehicle-level fields are required; fixed body: they live on the truck.
        CheckConstraint(
            "(type = 'trailer' AND external_length_m IS NOT NULL AND kerb_weight_kg IS NOT NULL"
            " AND max_gross_weight_kg IS NOT NULL AND axles IS NOT NULL)"
            " OR (type = 'fixed_body' AND external_length_m IS NULL AND kerb_weight_kg IS NULL"
            " AND max_gross_weight_kg IS NULL AND axles IS NULL)",
            name="ck_load_units_vehicle_fields",
        ),
        CheckConstraint(
            "external_length_m IS NULL OR (external_length_m > 0 AND kerb_weight_kg > 0"
            " AND max_gross_weight_kg >= kerb_weight_kg AND axles >= 1)",
            name="ck_load_units_vehicle_values",
        ),
        CheckConstraint(
            "internal_length_m > 0 AND internal_width_m > 0 AND internal_height_m > 0"
            " AND (door_height_m IS NULL OR door_height_m > 0)"
            " AND (ldm IS NULL OR ldm > 0) AND (pallet_places IS NULL OR pallet_places >= 0)",
            name="ck_load_units_cargo_space",
        ),
        # D108: securing equipment for load planning; NULL = not known.
        CheckConstraint(
            "(lashing_point_count IS NULL OR lashing_point_count >= 0)"
            " AND (lashing_point_capacity_dan IS NULL OR lashing_point_capacity_dan > 0)"
            " AND (load_lock_bars IS NULL OR load_lock_bars >= 0)",
            name="ck_load_units_securing",
        ),
        # D108: lashing straps carried and their lashing capacity (LC).
        CheckConstraint(
            "(lashing_strap_count IS NULL OR lashing_strap_count >= 0)"
            " AND (lashing_strap_capacity_dan IS NULL OR lashing_strap_capacity_dan > 0)",
            name="ck_load_units_straps",
        ),
        CheckConstraint(
            "lashing_strap_stf_dan IS NULL OR lashing_strap_stf_dan > 0",
            name="ck_load_units_strap_stf",
        ),
        CheckConstraint(
            "lease_valid_from IS NULL OR lease_valid_until IS NULL"
            " OR lease_valid_from <= lease_valid_until",
            name="ck_load_units_lease_period",
        ),
        # Leased / rented: the lease start is required (the end may be open); otherwise no dates.
        CheckConstraint(
            "(ownership IN ('leased', 'rented') AND lease_valid_from IS NOT NULL)"
            " OR (ownership NOT IN ('leased', 'rented') AND lease_valid_from IS NULL"
            " AND lease_valid_until IS NULL)",
            name="ck_load_units_lease_by_ownership",
        ),
        Index("ix_load_units_carrier_id", "carrier_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    type: Mapped[str] = mapped_column(String(20))
    truck_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("trucks.id", "fk_load_units_truck_id")
    )
    # Owner or holder.
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_load_units_carrier_id")
    )
    # Registration plate, or an invented identifier for a body that has no plate of its own.
    registration: Mapped[str] = mapped_column(String(30))
    body_type: Mapped[str] = mapped_column(String(20))
    # D55: how a trailer is coupled; NULL for a fixed body.
    coupling_type: Mapped[str | None] = mapped_column(String(20))
    # D75: model code (FB, FD, FS, CS, MEGA, COIL; invented thermo codes). NULL = no code.
    model_code: Mapped[str | None] = mapped_column(String(10))
    internal_length_m: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    internal_width_m: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    internal_height_m: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    door_height_m: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    external_length_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Semi-trailers: distance from the front of the trailer to the kingpin.
    kingpin_from_front_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    external_height_m: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    external_width_m: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    ldm: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    pallet_places: Mapped[int | None] = mapped_column(Integer)
    kerb_weight_kg: Mapped[int | None] = mapped_column(Integer)
    max_gross_weight_kg: Mapped[int | None] = mapped_column(Integer)
    axles: Mapped[int | None] = mapped_column(Integer)
    # D36 special features (simple choices on the load unit).
    xl_certified: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    coil_well: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    tir_cable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    top_loading: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    tail_lift: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Side doors (side loading on a body that has no curtains, e.g. a thermo FS, D75).
    side_doors: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D76: partition (bulkhead) from the roof; values are per load unit and used when partition
    # is true. Thickness in mm, step in pallet rows (1 row = 2 EUR pallets), minimum pallets per
    # compartment (EUR pallets).
    partition: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    partition_thickness_mm: Mapped[int] = mapped_column(Integer, server_default=text("50"))
    partition_step_pallet_rows: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    min_pallets_front: Mapped[int] = mapped_column(Integer, server_default=text("4"))
    min_pallets_rear: Mapped[int] = mapped_column(Integer, server_default=text("4"))
    # Largest share of the rear compartment (e.g. 0.333 = 1/3), when the machine limits it;
    # NULL = no limit.
    partition_max_rear_share: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    # D63: physically suitable for rail (craneable); Plan Check tests it.
    rail_craneable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D108: cargo securing equipment (load planning); NULL = not known (Plan Check: OPEN).
    lashing_point_count: Mapped[int | None] = mapped_column(Integer)
    lashing_point_capacity_dan: Mapped[int | None] = mapped_column(Integer)
    load_lock_bars: Mapped[int | None] = mapped_column(Integer)
    anti_slip_mats: Mapped[bool | None] = mapped_column(Boolean)
    lashing_strap_count: Mapped[int | None] = mapped_column(Integer)
    lashing_strap_capacity_dan: Mapped[int | None] = mapped_column(Integer)
    # Standard tension force STF of the straps (top-over lashing is sized by it, D108).
    lashing_strap_stf_dan: Mapped[int | None] = mapped_column(Integer)
    # D111: tail lift lifting capacity (only with a tail lift) and a pallet jack carried.
    tail_lift_capacity_kg: Mapped[int | None] = mapped_column(Integer)
    pallet_jack: Mapped[bool | None] = mapped_column(Boolean)
    # Relative to the holder `carrier_id`; see domain.equipment.Ownership.
    ownership: Mapped[str] = mapped_column(String(20), server_default=Ownership.OWN.value)
    # Dates, both ends inclusive. NULL end of a lease = open-ended.
    lease_valid_from: Mapped[date | None] = mapped_column(Date)
    lease_valid_until: Mapped[date | None] = mapped_column(Date)
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ReeferUnit(Base):
    """Refrigeration unit (the machine, at the front) of a reefer load unit (D47, D76): at most
    one per load unit. Power source and reefer service belong to the machine; the zones are
    served by its evaporators. Which body types may have one is checked in the domain."""

    __tablename__ = "reefer_units"
    __table_args__ = (
        UniqueConstraint("load_unit_id", name="uq_reefer_units_load_unit_id"),
        # Target of the composite foreign key of evaporators (an evaporator's machine must belong
        # to the same load unit).
        UniqueConstraint("id", "load_unit_id", name="uq_reefer_units_id_load_unit_id"),
        CheckConstraint(in_list("power_source", PowerSource), name="ck_reefer_units_power_source"),
        CheckConstraint("btrim(unit_name) <> ''", name="ck_reefer_units_unit_name_not_blank"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # The unique constraint above also serves lookups by load_unit_id.
    load_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("load_units.id", "fk_reefer_units_load_unit_id")
    )
    # Invented make and model in demo data.
    unit_name: Mapped[str] = mapped_column(String(100))
    power_source: Mapped[str] = mapped_column(String(10))
    # D27, D76: can be plugged in at the quay, on the vessel and at terminals; NULL = not known.
    plug_in_capable: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ReeferEvaporator(Base):
    """Evaporator (indoor unit) of a reefer unit (D76): FB and FS have one, FD two (front and
    rear of the partition). The counts are domain checks; the position is unique per machine."""

    __tablename__ = "reefer_evaporators"
    __table_args__ = (
        ForeignKeyConstraint(
            ["reefer_unit_id", "load_unit_id"],
            ["reefer_units.id", "reefer_units.load_unit_id"],
            ondelete="RESTRICT",
            name="fk_reefer_evaporators_reefer_unit_id",
        ),
        UniqueConstraint(
            "reefer_unit_id", "position", name="uq_reefer_evaporators_reefer_unit_id_position"
        ),
        # Target of the composite foreign key of compartments.
        UniqueConstraint("id", "load_unit_id", name="uq_reefer_evaporators_id_load_unit_id"),
        CheckConstraint(
            in_list("position", EvaporatorPosition), name="ck_reefer_evaporators_position"
        ),
        Index("ix_reefer_evaporators_load_unit_id", "load_unit_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    reefer_unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # Denormalised from the machine so that compartments can check the same load unit.
    load_unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    position: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Compartment(Base):
    """Temperature compartment (zone) of a reefer load unit (D47, D76).

    The model code fixes the zones (FB, FS one; FD two). `evaporator_id` is the evaporator
    serving this compartment (NULL = not recorded); an evaporator serves at most one compartment.
    """

    __tablename__ = "compartments"
    __table_args__ = (
        UniqueConstraint("load_unit_id", "number", name="uq_compartments_load_unit_id_number"),
        # The serving evaporator must belong to the same load unit (MATCH SIMPLE: skipped when
        # NULL).
        ForeignKeyConstraint(
            ["evaporator_id", "load_unit_id"],
            ["reefer_evaporators.id", "reefer_evaporators.load_unit_id"],
            ondelete="RESTRICT",
            name="fk_compartments_evaporator_id",
        ),
        UniqueConstraint("evaporator_id", name="uq_compartments_evaporator_id"),
        CheckConstraint("number >= 1", name="ck_compartments_number"),
        CheckConstraint(
            "pallet_places IS NULL OR pallet_places >= 0", name="ck_compartments_pallet_places"
        ),
        CheckConstraint("temperature_min <= temperature_max", name="ck_compartments_temperature"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # The unique constraint above also serves lookups by load_unit_id.
    load_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("load_units.id", "fk_compartments_load_unit_id")
    )
    evaporator_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    number: Mapped[int] = mapped_column(Integer)
    # Degrees Celsius, the range the compartment can hold.
    temperature_min: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    temperature_max: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    # Nominal EUR pallet places of this compartment (optional); with a partition they come from
    # the partition position (domain.equipment.partition_positions). Per pallet type: pallet_types.
    pallet_places: Mapped[int | None] = mapped_column(Integer)
    # The set point of this compartment is controlled independently of the others (D76).
    independently_controlled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class EquipmentQualification(Base):
    """Equipment eligibility period (D70, D67): ATP, inspection, tail lift, GDP mapping, ADR."""

    __tablename__ = "equipment_qualifications"
    __table_args__ = (
        CheckConstraint(
            in_list("type", EquipmentQualificationType), name="ck_equipment_qualifications_type"
        ),
        CheckConstraint("valid_from <= valid_until", name="ck_equipment_qualifications_period"),
        # Exactly one subject.
        CheckConstraint(
            "num_nonnulls(truck_id, dolly_id, load_unit_id, reefer_unit_id) = 1",
            name="ck_equipment_qualifications_one_subject",
        ),
        # D76: reefer service belongs to a reefer unit, and a reefer unit takes nothing else.
        CheckConstraint(
            "(type = 'reefer_service') = (reefer_unit_id IS NOT NULL)",
            name="ck_equipment_qualifications_reefer_service",
        ),
        CheckConstraint(
            f"type NOT IN ({LOAD_UNIT_ONLY_TYPES_SQL}) OR load_unit_id IS NOT NULL",
            name="ck_equipment_qualifications_load_unit_only_types",
        ),
        CheckConstraint(
            "class_code IS NULL OR btrim(class_code) <> ''",
            name="ck_equipment_qualifications_class_code_not_blank",
        ),
        # History (D67): periods of one subject and type never overlap (both ends inclusive).
        # The subject is spread over four columns; the CHECK above makes exactly one non-null, so
        # coalesce() yields a single key. (Needs btree_gist, created in c52d8e3f1a47.)
        ExcludeConstraint(
            (text("coalesce(truck_id, dolly_id, load_unit_id, reefer_unit_id)"), "="),
            ("type", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_equipment_qualifications_no_overlap",
        ),
        Index("ix_equipment_qualifications_truck_id", "truck_id"),
        Index("ix_equipment_qualifications_dolly_id", "dolly_id"),
        Index("ix_equipment_qualifications_load_unit_id", "load_unit_id"),
        Index("ix_equipment_qualifications_reefer_unit_id", "reefer_unit_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    truck_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("trucks.id", "fk_equipment_qualifications_truck_id")
    )
    dolly_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("dollies.id", "fk_equipment_qualifications_dolly_id")
    )
    load_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("load_units.id", "fk_equipment_qualifications_load_unit_id")
    )
    reefer_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("reefer_units.id", "fk_equipment_qualifications_reefer_unit_id")
    )
    type: Mapped[str] = mapped_column(String(30))
    # Optional classification, e.g. the ATP class of a thermo body.
    class_code: Mapped[str | None] = mapped_column(String(10))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    document_ref: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Countries and road restrictions (2B-3a, D84). Reference data with a source per row; the
# legal values are never written from memory. Plan Check uses them in phase 5.

_REGION_CHECK = (
    "region IS NULL OR (region ~ '^[A-Z]{2}-[A-Z0-9]{1,3}$' AND left(region, 2) = country)"
)
# Month 1-12 and day 1-31 (the exact day per month is checked by domain.restrictions.month_day).
_SEASON_CHECK = (
    "(season_start IS NULL) = (season_end IS NULL)"
    " AND (season_start IS NULL OR (season_start / 100 BETWEEN 1 AND 12"
    " AND season_start % 100 BETWEEN 1 AND 31 AND season_end / 100 BETWEEN 1 AND 12"
    " AND season_end % 100 BETWEEN 1 AND 31))"
)


_KG_TYPES = _sql_list([t.value for t, u in UNIT_BY_TYPE.items() if u is LimitUnit.KG])
_TUNNEL_CATEGORIES = _sql_list(ADR_TUNNEL_CATEGORIES)
_MM_TYPES = _sql_list([t.value for t, u in UNIT_BY_TYPE.items() if u is LimitUnit.MM])


class Country(Base):
    """A country that matters for road rules (D84). Key: ISO 3166-1 alpha-2 code."""

    __tablename__ = "countries"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z]{2}$'", name="ck_countries_code"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_countries_currency"),
        CheckConstraint(
            "btrim(name_en) <> '' AND btrim(name_fi) <> ''", name="ck_countries_names_not_blank"
        ),
    )

    code: Mapped[str] = mapped_column(String(2), primary_key=True)
    name_en: Mapped[str] = mapped_column(String(100))
    name_fi: Mapped[str] = mapped_column(String(100))
    time_zone: Mapped[str] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3))
    eu_member: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class CountryRule(Base):
    """General road rules of a country for one validity period (D67, D84). NULL = not recorded."""

    __tablename__ = "country_rules"
    __table_args__ = (
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_country_rules_period"
        ),
        ExcludeConstraint(
            ("country", "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_country_rules_no_overlap",
        ),
        CheckConstraint(in_list("toll_system", TollSystem), name="ck_country_rules_toll_system"),
        CheckConstraint(
            "(truck_speed_motorway_kmh IS NULL OR truck_speed_motorway_kmh BETWEEN 1 AND 200)"
            " AND (truck_speed_other_kmh IS NULL OR truck_speed_other_kmh BETWEEN 1 AND 200)",
            name="ck_country_rules_speeds",
        ),
        CheckConstraint(
            "(speed_over_gross_weight_kg IS NULL) = (speed_weight_basis IS NULL)"
            " AND (speed_over_gross_weight_kg IS NULL OR speed_over_gross_weight_kg > 0)"
            " AND (speed_weight_basis IS NULL OR "
            + in_list("speed_weight_basis", WeightBasis)
            + ") AND ((truck_speed_motorway_kmh IS NULL AND truck_speed_other_kmh IS NULL)"
            " OR speed_over_gross_weight_kg IS NOT NULL)",
            name="ck_country_rules_speed_class",
        ),
        CheckConstraint(
            "(max_gross_weight_kg IS NULL OR max_gross_weight_kg > 0)"
            " AND (max_length_mm IS NULL OR max_length_mm > 0)",
            name="ck_country_rules_limits",
        ),
        CheckConstraint(
            _SEASON_CHECK.replace("season_", "winter_equipment_"),
            name="ck_country_rules_winter_season",
        ),
        *_source_checks("country_rules"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    country: Mapped[str] = mapped_column(
        String(2), _fk("countries.code", "fk_country_rules_country")
    )
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    # Speed limits for heavy goods vehicles: motorways, and other roads outside built-up areas.
    truck_speed_motorway_kmh: Mapped[int | None] = mapped_column(SmallInteger)
    truck_speed_other_kmh: Mapped[int | None] = mapped_column(SmallInteger)
    # D87: the vehicle class the speeds apply to (over this gross weight, of the vehicle or the
    # combination). Required once a speed is recorded.
    speed_over_gross_weight_kg: Mapped[int | None] = mapped_column(Integer)
    speed_weight_basis: Mapped[str | None] = mapped_column(String(15))
    # D89: maximum gross weight and length of a semi-trailer combination (tractor and
    # semi-trailer, five axles) in national traffic on the general road network. Other axle
    # counts and full-trailer combinations are in the note. The EU limit for international
    # traffic is domain.eu_limits; Plan Check uses the strictest value along the route.
    max_gross_weight_kg: Mapped[int | None] = mapped_column(Integer)
    max_length_mm: Mapped[int | None] = mapped_column(Integer)
    # D89: only whether HCT/EMS combinations are allowed in the country at all (possibly in one
    # region only, see the note); their limits and networks are road_restrictions rows of type
    # hct_route, with a region where they apply only there.
    hct_allowed: Mapped[bool | None] = mapped_column(Boolean)
    # Season of winter equipment requirements, MMDD (may run over the new year).
    winter_equipment_start: Mapped[int | None] = mapped_column(SmallInteger)
    winter_equipment_end: Mapped[int | None] = mapped_column(SmallInteger)
    toll_system: Mapped[str | None] = mapped_column(String(20))
    posted_worker_declaration: Mapped[bool | None] = mapped_column(Boolean)
    cabotage_note: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class PublicHoliday(Base):
    """A holiday that a country's road rules refer to, nationwide or in one region (ISO 3166-2,
    e.g. DE-BY) (D84). Only the holidays the rules name: e.g. Germany's driving ban lists its own
    days (§ 30(4) StVO), so a regional holiday outside that list is not a row here."""

    __tablename__ = "public_holidays"
    __table_args__ = (
        UniqueConstraint(
            "country",
            "region",
            "holiday_date",
            name="uq_public_holidays_country_region_date",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(_REGION_CHECK, name="ck_public_holidays_region"),
        CheckConstraint("btrim(name_local) <> ''", name="ck_public_holidays_name_not_blank"),
        Index("ix_public_holidays_date", "holiday_date"),
        *_source_checks("public_holidays"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    country: Mapped[str] = mapped_column(
        String(2), _fk("countries.code", "fk_public_holidays_country")
    )
    region: Mapped[str | None] = mapped_column(String(6))
    holiday_date: Mapped[date] = mapped_column(Date)
    name_local: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str | None] = mapped_column(String(120))
    source_url: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class RoadRestriction(Base):
    """A driving ban, a weight or dimension limit, an HCT route, an ADR tunnel or an environmental
    zone in a country, a region or on a road section (D84). Rules: domain/restrictions.py."""

    __tablename__ = "road_restrictions"
    __table_args__ = (
        CheckConstraint(
            in_list("restriction_type", RestrictionType), name="ck_road_restrictions_type"
        ),
        CheckConstraint(
            f"limit_unit IS NULL OR {in_list('limit_unit', LimitUnit)}",
            name="ck_road_restrictions_limit_unit",
        ),
        CheckConstraint(in_list("load_state", LoadState), name="ck_road_restrictions_load_state"),
        CheckConstraint(
            in_list("weight_basis", WeightBasis), name="ck_road_restrictions_weight_basis"
        ),
        CheckConstraint(
            f"solo_tractor IS NULL OR (restriction_type = 'driving_ban'"
            f" AND {in_list('solo_tractor', SoloTractor)})",
            name="ck_road_restrictions_solo_tractor",
        ),
        # A limit has a positive value in its unit; other types have none (validate_restriction).
        # coalesce(): a NULL would make the expression unknown, and CHECK lets unknown pass.
        CheckConstraint(
            f"(restriction_type IN ({_KG_TYPES}) AND coalesce(limit_value, 0) > 0"
            " AND coalesce(limit_unit, '') = 'kg')"
            f" OR (restriction_type IN ({_MM_TYPES}) AND coalesce(limit_value, 0) > 0"
            " AND coalesce(limit_unit, '') = 'mm')"
            f" OR (restriction_type NOT IN ({_KG_TYPES}, {_MM_TYPES})"
            " AND limit_value IS NULL AND limit_unit IS NULL)",
            name="ck_road_restrictions_limit",
        ),
        CheckConstraint(
            "(restriction_type = 'adr_tunnel') = (tunnel_category IS NOT NULL)"
            f" AND (tunnel_category IS NULL OR tunnel_category IN ({_TUNNEL_CATEGORIES}))",
            name="ck_road_restrictions_tunnel_category",
        ),
        CheckConstraint(
            f"exemptions <@ ARRAY[{_sql_list([e.value for e in Exemption])}]::varchar[]",
            name="ck_road_restrictions_exemptions",
        ),
        CheckConstraint(
            "over_gross_weight_kg IS NULL OR over_gross_weight_kg > 0",
            name="ck_road_restrictions_over_gross_weight",
        ),
        UniqueConstraint("code", name="uq_road_restrictions_code"),
        CheckConstraint("code ~ '^[A-Z]{2}-[A-Z0-9-]+$'", name="ck_road_restrictions_code"),
        CheckConstraint(_REGION_CHECK, name="ck_road_restrictions_region"),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_road_restrictions_period"
        ),
        CheckConstraint(
            "road_ref IS NULL OR btrim(road_ref) <> ''", name="ck_road_restrictions_road_ref"
        ),
        # Target of the windows' composite key: only driving bans have windows.
        UniqueConstraint("id", "restriction_type", name="uq_road_restrictions_id_type"),
        Index("ix_road_restrictions_country_type", "country", "restriction_type"),
        *_source_checks("road_restrictions"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # Stable key of a reference row, e.g. DE-SUNDAY-HOLIDAY-BAN; the loader matches on it.
    code: Mapped[str] = mapped_column(String(60))
    country: Mapped[str] = mapped_column(
        String(2), _fk("countries.code", "fk_road_restrictions_country")
    )
    region: Mapped[str | None] = mapped_column(String(6))
    road_ref: Mapped[str | None] = mapped_column(String(40))  # e.g. a road number
    section: Mapped[str | None] = mapped_column(Text)  # where on the road, in words
    restriction_type: Mapped[str] = mapped_column(String(30))
    limit_value: Mapped[int | None] = mapped_column(Integer)
    limit_unit: Mapped[str | None] = mapped_column(String(2))
    tunnel_category: Mapped[str | None] = mapped_column(String(1))
    # Who it applies to: vehicles over this permissible gross weight (NULL = all), ADR only,
    # load state.
    over_gross_weight_kg: Mapped[int | None] = mapped_column(Integer)
    weight_basis: Mapped[str] = mapped_column(
        String(15), server_default=text("'vehicle'"), default=WeightBasis.VEHICLE.value
    )
    # Also any truck towing a trailer, whatever its weight (e.g. § 30(3) StVO).
    with_trailer_any_weight: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False
    )
    # Driving bans: a tractor unit without a trailer (D85). NULL = not recorded.
    solo_tractor: Mapped[str | None] = mapped_column(String(15))
    adr_only: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    load_state: Mapped[str] = mapped_column(
        String(10), server_default=text("'any'"), default=LoadState.ANY.value
    )
    exemptions: Mapped[list[str]] = mapped_column(
        ARRAY(String(30)), server_default=text("'{}'::varchar[]"), default=list
    )
    note: Mapped[str | None] = mapped_column(Text)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    source_url: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class RoadRestrictionWindow(Base):
    """When a driving ban applies (D84): weekdays, public holidays, the day before one, or one
    calendar date; a local time within one day, optionally only in a yearly season (MMDD).
    Rules: BanWindow."""

    __tablename__ = "road_restriction_windows"
    __table_args__ = (
        ForeignKeyConstraint(
            ["restriction_id", "restriction_type"],
            ["road_restrictions.id", "road_restrictions.restriction_type"],
            ondelete="RESTRICT",
            name="fk_road_restriction_windows_restriction",
        ),
        CheckConstraint(
            "restriction_type = 'driving_ban'", name="ck_road_restriction_windows_driving_ban"
        ),
        CheckConstraint(in_list("kind", WindowKind), name="ck_road_restriction_windows_kind"),
        CheckConstraint(
            "end_time IS NULL OR end_time > start_time", name="ck_road_restriction_windows_times"
        ),
        # Distinct weekdays: checked by BanWindow (a CHECK cannot hold a subquery).
        CheckConstraint(
            "(kind = 'weekdays') = (cardinality(weekdays) > 0)"
            " AND weekdays <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]",
            name="ck_road_restriction_windows_weekdays",
        ),
        CheckConstraint(_SEASON_CHECK, name="ck_road_restriction_windows_season"),
        CheckConstraint(
            "(kind = 'date') = (on_date IS NOT NULL) AND (kind <> 'date' OR season_start IS NULL)",
            name="ck_road_restriction_windows_date",
        ),
        Index("ix_road_restriction_windows_restriction_id", "restriction_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    restriction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    restriction_type: Mapped[str] = mapped_column(
        String(30), server_default=text("'driving_ban'"), default=RestrictionType.DRIVING_BAN.value
    )
    kind: Mapped[str] = mapped_column(String(20))
    weekdays: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), server_default=text("'{}'::smallint[]"), default=list
    )
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)  # NULL = until midnight
    season_start: Mapped[int | None] = mapped_column(SmallInteger)  # MMDD
    season_end: Mapped[int | None] = mapped_column(SmallInteger)
    on_date: Mapped[date | None] = mapped_column(Date)  # kind 'date' only
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Ferry and rail lines (2B-3c, D62, D63, D94). A route is a sequence of stops; a schedule is
# a weekly pattern with the local time at every stop; a departure ("lähtö") is one dated trip.


class LineOperator(Base):
    """A ferry or rail operator (demo names only, rule 5)."""

    __tablename__ = "line_operators"
    __table_args__ = (
        UniqueConstraint("name", name="uq_line_operators_name"),
        UniqueConstraint("id", "mode", name="uq_line_operators_id_mode"),
        CheckConstraint(in_list("mode", LineMode), name="ck_line_operators_mode"),
        CheckConstraint("btrim(name) <> ''", name="ck_line_operators_name_not_blank"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(10))
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Vessel(Base):
    """A ship of a ferry operator (D27, D46, D94)."""

    __tablename__ = "vessels"
    __table_args__ = (
        ForeignKeyConstraint(
            ["operator_id", "operator_mode"],
            ["line_operators.id", "line_operators.mode"],
            ondelete="RESTRICT",
            name="fk_vessels_operator_id",
        ),
        CheckConstraint("operator_mode = 'ferry'", name="ck_vessels_operator_mode"),
        UniqueConstraint("name", name="uq_vessels_name"),
        UniqueConstraint("id", "operator_id", name="uq_vessels_id_operator_id"),
        CheckConstraint(in_list("vessel_type", VesselType), name="ck_vessels_vessel_type"),
        CheckConstraint("btrim(name) <> ''", name="ck_vessels_name_not_blank"),
        CheckConstraint(
            "(lane_metres IS NULL OR lane_metres > 0)"
            " AND (deck_height_mm IS NULL OR deck_height_mm > 0)"
            " AND (reefer_plug_count IS NULL OR reefer_plug_count >= 0)",
            name="ck_vessels_capacities",
        ),
        CheckConstraint(
            "(accompanied OR unaccompanied) AND (accompanied OR NOT driver_cabins)",
            name="ck_vessels_units",
        ),
        Index("ix_vessels_operator_id", "operator_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    operator_mode: Mapped[str] = mapped_column(
        String(10), server_default=text("'ferry'"), default=LineMode.FERRY.value
    )
    name: Mapped[str] = mapped_column(String(200))
    vessel_type: Mapped[str] = mapped_column(String(10))
    lane_metres: Mapped[int | None] = mapped_column(Integer)
    # Free height of the lowest freight deck; NULL = not recorded.
    deck_height_mm: Mapped[int | None] = mapped_column(Integer)
    reefer_plug_count: Mapped[int | None] = mapped_column(Integer)
    # Units carried: accompanied combinations (with driver) and/or unaccompanied trailers.
    accompanied: Mapped[bool] = mapped_column(Boolean)
    unaccompanied: Mapped[bool] = mapped_column(Boolean)
    # Cabins for drivers: whether the crossing can count as rest (D23; conditions from
    # 561/2006 in phase 5). Information, not a requirement: short crossings have none.
    driver_cabins: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class VesselAdrClass(Base):
    """How a vessel accepts one dangerous goods class (D46, D94); no row = not recorded."""

    __tablename__ = "vessel_adr_classes"
    __table_args__ = (
        CheckConstraint(
            f"adr_class IN ({_sql_list(list(ADR_CLASSES))})", name="ck_vessel_adr_classes_class"
        ),
        CheckConstraint(
            in_list("acceptance", AdrAcceptance), name="ck_vessel_adr_classes_acceptance"
        ),
    )

    vessel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("vessels.id", "fk_vessel_adr_classes_vessel_id"), primary_key=True
    )
    adr_class: Mapped[str] = mapped_column(String(4), primary_key=True)
    acceptance: Mapped[str] = mapped_column(String(15))
    # e.g. which deck, or only with an open deck position.
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LineRoute(Base):
    """One direction of a line (D62: each direction is its own route) with its defaults."""

    __tablename__ = "line_routes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["operator_id", "mode"],
            ["line_operators.id", "line_operators.mode"],
            ondelete="RESTRICT",
            name="fk_line_routes_operator_id",
        ),
        UniqueConstraint("name", name="uq_line_routes_name"),
        UniqueConstraint("id", "mode", name="uq_line_routes_id_mode"),
        UniqueConstraint("id", "mode", "operator_id", name="uq_line_routes_id_mode_operator_id"),
        CheckConstraint(in_list("mode", LineMode), name="ck_line_routes_mode"),
        CheckConstraint("btrim(name) <> ''", name="ck_line_routes_name_not_blank"),
        # Mirrors domain.lines.validate_route.
        CheckConstraint(
            "(accompanied OR unaccompanied) AND (mode = 'ferry' OR NOT accompanied)"
            " AND (checkin_minutes IS NULL OR (accompanied AND checkin_minutes >= 0))"
            " AND (cutoff_minutes IS NULL OR (unaccompanied AND cutoff_minutes >= 0))"
            " AND (dg_declaration_hours IS NULL OR dg_declaration_hours >= 0)",
            name="ck_line_routes_units_and_defaults",
        ),
        Index("ix_line_routes_operator_id", "operator_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    mode: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(200))
    accompanied: Mapped[bool] = mapped_column(Boolean)
    unaccompanied: Mapped[bool] = mapped_column(Boolean)
    # Defaults in minutes before departure: check-in for accompanied units, cut-off for
    # unaccompanied ones (a stop or a departure may override them).
    checkin_minutes: Mapped[int | None] = mapped_column(Integer)
    cutoff_minutes: Mapped[int | None] = mapped_column(Integer)
    # Dangerous goods declaration deadline, hours before departure (D46).
    dg_declaration_hours: Mapped[int | None] = mapped_column(Integer)
    # e.g. the loading gauge of a rail route (profile codes come with Plan Check, phase 5).
    note: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = _archived_at()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LineRouteStop(Base):
    """A stop of a route: a port (ferry) or a rail terminal (rail), in order."""

    __tablename__ = "line_route_stops"
    __table_args__ = (
        ForeignKeyConstraint(
            ["route_id", "route_mode"],
            ["line_routes.id", "line_routes.mode"],
            ondelete="RESTRICT",
            name="fk_line_route_stops_route_id",
        ),
        ForeignKeyConstraint(
            ["location_id", "location_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_line_route_stops_location_id",
        ),
        CheckConstraint(
            "(route_mode = 'ferry' AND location_type = 'port')"
            " OR (route_mode = 'rail' AND location_type = 'rail_terminal')",
            name="ck_line_route_stops_location_type",
        ),
        CheckConstraint("sequence >= 1", name="ck_line_route_stops_sequence"),
        CheckConstraint("loading OR unloading", name="ck_line_route_stops_handles_units"),
        Index("ix_line_route_stops_location_id", "location_id"),
    )

    route_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    sequence: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    route_mode: Mapped[str] = mapped_column(String(10))
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    location_type: Mapped[str] = mapped_column(String(20))
    loading: Mapped[bool] = mapped_column(Boolean)
    unloading: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LineSchedule(Base):
    """Weekly pattern of a route (D67 validity): the first departure's ISO weekday, the vessel
    (ferry, optional) and the local time at every stop (line_schedule_calls).

    Patterns of one sailing (route, weekday, first departure time) must not overlap in validity;
    domain.lines.validate_schedule_periods checks it (the time is in the calls table).
    """

    __tablename__ = "line_schedules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["route_id", "route_mode", "operator_id"],
            ["line_routes.id", "line_routes.mode", "line_routes.operator_id"],
            ondelete="RESTRICT",
            name="fk_line_schedules_route_id",
        ),
        # The vessel belongs to the route's operator.
        ForeignKeyConstraint(
            ["vessel_id", "operator_id"],
            ["vessels.id", "vessels.operator_id"],
            ondelete="RESTRICT",
            name="fk_line_schedules_vessel_id",
        ),
        Index("ix_line_schedules_vessel_id", "vessel_id"),
        UniqueConstraint("id", "route_id", name="uq_line_schedules_id_route_id"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_line_schedules_weekday"),
        # Rail has no vessel; a ferry schedule may leave it open (assigned per departure).
        CheckConstraint(
            "route_mode = 'ferry' OR vessel_id IS NULL", name="ck_line_schedules_vessel"
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_line_schedules_period"
        ),
        Index("ix_line_schedules_route_id", "route_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    route_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    route_mode: Mapped[str] = mapped_column(String(10))
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    weekday: Mapped[int] = mapped_column(SmallInteger)
    vessel_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


_CALL_CHECKS = (
    "(arrival_day IS NULL) = (arrival_time IS NULL)"
    " AND (departure_day IS NULL) = (departure_time IS NULL)"
    " AND (arrival_day IS NULL OR arrival_day BETWEEN 0 AND 14)"
    " AND (departure_day IS NULL OR departure_day BETWEEN 0 AND 14)"
    " AND (arrival_day IS NOT NULL OR departure_day IS NOT NULL)"
)


class LineScheduleCall(Base):
    """Local arrival and departure at one stop of a weekly schedule, as day offsets from the
    first departure; optional cut-off override in minutes before the departure there."""

    __tablename__ = "line_schedule_calls"
    __table_args__ = (
        ForeignKeyConstraint(
            ["schedule_id", "route_id"],
            ["line_schedules.id", "line_schedules.route_id"],
            ondelete="RESTRICT",
            name="fk_line_schedule_calls_schedule_id",
        ),
        ForeignKeyConstraint(
            ["route_id", "sequence"],
            ["line_route_stops.route_id", "line_route_stops.sequence"],
            ondelete="RESTRICT",
            name="fk_line_schedule_calls_stop",
        ),
        CheckConstraint(_CALL_CHECKS, name="ck_line_schedule_calls_times"),
        CheckConstraint(
            "cutoff_minutes IS NULL OR cutoff_minutes >= 0",
            name="ck_line_schedule_calls_cutoff",
        ),
    )

    schedule_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    sequence: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    route_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    arrival_day: Mapped[int | None] = mapped_column(SmallInteger)
    arrival_time: Mapped[time | None] = mapped_column(Time)
    departure_day: Mapped[int | None] = mapped_column(SmallInteger)
    departure_time: Mapped[time | None] = mapped_column(Time)
    cutoff_minutes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LineDeparture(Base):
    """One dated trip of a route ("lähtö"), generated from a schedule or entered by hand.

    Generating only adds missing departures; an existing one is never edited or deleted by it
    (rules 8 and 9). Bookings refer to a departure (line_bookings, 2C).
    """

    __tablename__ = "line_departures"
    __table_args__ = (
        ForeignKeyConstraint(
            ["route_id", "route_mode", "operator_id"],
            ["line_routes.id", "line_routes.mode", "line_routes.operator_id"],
            ondelete="RESTRICT",
            name="fk_line_departures_route_id",
        ),
        # The vessel belongs to the route's operator.
        ForeignKeyConstraint(
            ["vessel_id", "operator_id"],
            ["vessels.id", "vessels.operator_id"],
            ondelete="RESTRICT",
            name="fk_line_departures_vessel_id",
        ),
        Index("ix_line_departures_vessel_id", "vessel_id"),
        ForeignKeyConstraint(
            ["schedule_id", "route_id"],
            ["line_schedules.id", "line_schedules.route_id"],
            ondelete="RESTRICT",
            name="fk_line_departures_schedule_id",
        ),
        UniqueConstraint("id", "route_id", name="uq_line_departures_id_route_id"),
        UniqueConstraint(
            "schedule_id", "service_date", name="uq_line_departures_schedule_id_service_date"
        ),
        CheckConstraint(in_list("status", DepartureStatus), name="ck_line_departures_status"),
        CheckConstraint(
            "route_mode = 'ferry' OR vessel_id IS NULL", name="ck_line_departures_vessel"
        ),
        CheckConstraint(
            "(checkin_minutes IS NULL OR checkin_minutes >= 0)"
            " AND (cutoff_minutes IS NULL OR cutoff_minutes >= 0)",
            name="ck_line_departures_overrides",
        ),
        Index("ix_line_departures_route_id_service_date", "route_id", "service_date"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    route_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    route_mode: Mapped[str] = mapped_column(String(10))
    # NULL = an extra departure entered by hand.
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Local date of the first departure.
    service_date: Mapped[date] = mapped_column(Date)
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vessel_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(
        String(10), server_default=text("'planned'"), default=DepartureStatus.PLANNED.value
    )
    # Overrides of the route's defaults for this departure.
    checkin_minutes: Mapped[int | None] = mapped_column(Integer)
    cutoff_minutes: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LineDepartureCall(Base):
    """Planned and estimated times of a departure at one stop."""

    __tablename__ = "line_departure_calls"
    __table_args__ = (
        ForeignKeyConstraint(
            ["departure_id", "route_id"],
            ["line_departures.id", "line_departures.route_id"],
            ondelete="RESTRICT",
            name="fk_line_departure_calls_departure_id",
        ),
        ForeignKeyConstraint(
            ["route_id", "sequence"],
            ["line_route_stops.route_id", "line_route_stops.sequence"],
            ondelete="RESTRICT",
            name="fk_line_departure_calls_stop",
        ),
        CheckConstraint(
            "(arrives_at IS NOT NULL OR departs_at IS NOT NULL)"
            " AND (arrives_at IS NULL OR departs_at IS NULL OR arrives_at < departs_at)"
            " AND (cutoff_at IS NULL OR (departs_at IS NOT NULL AND cutoff_at <= departs_at))",
            name="ck_line_departure_calls_times",
        ),
        CheckConstraint(
            "(estimated_arrives_at IS NULL AND estimated_departs_at IS NULL)"
            " = (estimated_at IS NULL)",
            name="ck_line_departure_calls_estimate",
        ),
    )

    departure_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    sequence: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    route_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    arrives_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    departs_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last moment for unaccompanied units at this stop (the route's or the stop's default).
    cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Latest estimate, its source (e.g. operator notice) and when it was given.
    estimated_arrives_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_departs_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimate_source: Mapped[str | None] = mapped_column(Text)
    estimated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Cargo crime risk and border waiting times (2B-3e, D95). Planning information: the system
# shows it and Plan Check warns (phase 5), the planner decides. Missing data = unknown, not low.


class CargoCrimeReport(Base):
    """A published monthly incident report that was read (D95).

    A report row without a count for a country means "read, country not named", which differs
    from a month whose report was not read at all.
    """

    __tablename__ = "cargo_crime_reports"
    __table_args__ = (
        CheckConstraint("extract(day FROM report_month) = 1", name="ck_cargo_crime_reports_month"),
        CheckConstraint("btrim(source_name) <> ''", name="ck_cargo_crime_reports_source_name"),
        UniqueConstraint("source_name", "report_month", name="uq_cargo_crime_reports_month"),
        *_source_checks("cargo_crime_reports"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # Who published the figures, e.g. the reporting association and the outlet quoting it.
    source_name: Mapped[str] = mapped_column(String(120))
    report_month: Mapped[date] = mapped_column(Date)  # first day of the month
    # Which countries the report names, e.g. "top five countries only".
    coverage_note: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class CargoCrimeCount(Base):
    """Reported incidents in one country in one report (D95). Reported, not risk per km."""

    __tablename__ = "cargo_crime_counts"
    __table_args__ = (
        CheckConstraint(_COUNTRY_CHECK, name="ck_cargo_crime_counts_country"),
        CheckConstraint("incident_count >= 0", name="ck_cargo_crime_counts_incident_count"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        _fk("cargo_crime_reports.id", "fk_cargo_crime_counts_report_id"),
        primary_key=True,
    )
    # No FK to countries: reports name countries outside the planning countries too.
    country: Mapped[str] = mapped_column(String(2), primary_key=True)
    incident_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class RiskArea(Base):
    """A country, region or road with a raised cargo crime level 1-5 for a period (D67, D95).

    The level is always a human classification, so every row states its basis. A data row links
    to its source; an expert estimate may have none. Periods of the same country, region and
    road must not overlap, but a country row and a road row in it may: the higher level wins
    (domain.risks.effective_risk_level).
    """

    __tablename__ = "risk_areas"
    __table_args__ = (
        CheckConstraint(_COUNTRY_CHECK, name="ck_risk_areas_country"),
        CheckConstraint(_REGION_CHECK, name="ck_risk_areas_region"),
        CheckConstraint("road_ref IS NULL OR btrim(road_ref) <> ''", name="ck_risk_areas_road_ref"),
        CheckConstraint(
            f"level IN ({', '.join(str(v) for v in RISK_LEVELS)})", name="ck_risk_areas_level"
        ),
        CheckConstraint(in_list("source_type", RiskSourceType), name="ck_risk_areas_source_type"),
        CheckConstraint("btrim(basis) <> ''", name="ck_risk_areas_basis"),
        CheckConstraint(
            "source_url IS NULL OR source_url ~ '^https://'", name="ck_risk_areas_source_url"
        ),
        CheckConstraint(
            "source_type <> 'data' OR source_url IS NOT NULL", name="ck_risk_areas_data_source"
        ),
        CheckConstraint("checked_on >= DATE '2026-01-01'", name="ck_risk_areas_checked_on"),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_risk_areas_period"
        ),
        ExcludeConstraint(
            ("country", "="),
            (text("coalesce(region, '')"), "="),
            (text("coalesce(road_ref, '')"), "="),
            (text("daterange(valid_from, valid_until, '[]')"), "&&"),
            using="gist",
            name="ex_risk_areas_no_overlap",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    country: Mapped[str] = mapped_column(String(2))
    region: Mapped[str | None] = mapped_column(String(6))  # ISO 3166-2
    road_ref: Mapped[str | None] = mapped_column(String(40))  # e.g. E19
    section: Mapped[str | None] = mapped_column(Text)  # where on the road, in words
    level: Mapped[int] = mapped_column(SmallInteger)
    source_type: Mapped[str] = mapped_column(String(20))
    basis: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class BorderWaitObservation(Base):
    """One heavy-traffic waiting time at a border crossing (D95; refines D92's planning value).

    Demo rows carry the note DEMO_WAIT_NOTE and are never mixed with real ones in estimates.
    """

    __tablename__ = "border_wait_observations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id"],
            ["border_crossing_details.location_id"],
            ondelete="RESTRICT",
            name="fk_border_wait_observations_location_id",
        ),
        CheckConstraint(
            in_list("direction", WaitDirection), name="ck_border_wait_observations_direction"
        ),
        CheckConstraint(
            in_list("source_type", WaitSourceType), name="ck_border_wait_observations_source_type"
        ),
        CheckConstraint("wait_minutes >= 0", name="ck_border_wait_observations_wait_minutes"),
        CheckConstraint(
            "source_url IS NULL OR source_url ~ '^https://'",
            name="ck_border_wait_observations_source_url",
        ),
        CheckConstraint(
            "source_type NOT IN ('historical_avg', 'official_feed') OR source_url IS NOT NULL",
            name="ck_border_wait_observations_published_source",
        ),
        CheckConstraint(
            f"source_type <> 'demo' OR coalesce(note, '') = '{DEMO_WAIT_NOTE}'",
            name="ck_border_wait_observations_demo_note",
        ),
        UniqueConstraint(
            "location_id",
            "direction",
            "observed_at",
            "source_type",
            name="uq_border_wait_observations_observation",
        ),
        Index("ix_border_wait_observations_location_observed", "location_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    direction: Mapped[str] = mapped_column(String(10))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    wait_minutes: Mapped[int] = mapped_column(Integer)
    source_type: Mapped[str] = mapped_column(String(20))
    source_url: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Routing suggestions and LTL linehauls (2B-3c part 2, D64, D96). Settings the system
# suggests from; the dispatcher decides (rule 8). Validity as periods (D67).


class RoutingPreference(Base):
    """Suggested routing for a country pair (D64, D96): the via point on the foreign side of the
    sea leg, optionally the line route, onward road or rail, and a border crossing.

    origin_country NULL = any origin. postal_prefix narrows the destination (later use); a more
    specific matching row replaces less specific ones (domain.routing.suggest). Rows of equal
    priority are alternatives. Road only = no via point, a border crossing instead.
    """

    __tablename__ = "routing_preferences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["via_point_id", "via_point_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_routing_preferences_via_point",
        ),
        ForeignKeyConstraint(
            ["line_route_id", "line_route_mode"],
            ["line_routes.id", "line_routes.mode"],
            ondelete="RESTRICT",
            name="fk_routing_preferences_line_route",
        ),
        ForeignKeyConstraint(
            ["onward_route_id", "onward_route_mode"],
            ["line_routes.id", "line_routes.mode"],
            ondelete="RESTRICT",
            name="fk_routing_preferences_onward_route",
        ),
        ForeignKeyConstraint(
            ["crossing_location_id", "crossing_location_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_routing_preferences_crossing",
        ),
        CheckConstraint(
            "destination_country ~ '^[A-Z]{2}$'"
            " AND (origin_country IS NULL OR origin_country ~ '^[A-Z]{2}$')"
            " AND (origin_country IS NULL OR origin_country <> destination_country)",
            name="ck_routing_preferences_countries",
        ),
        CheckConstraint(
            "postal_prefix IS NULL OR postal_prefix ~ '^[0-9A-Z]{1,10}$'",
            name="ck_routing_preferences_postal_prefix",
        ),
        CheckConstraint("priority >= 1", name="ck_routing_preferences_priority"),
        CheckConstraint(
            in_list("onward_mode", OnwardMode), name="ck_routing_preferences_onward_mode"
        ),
        # Mirrors domain.routing.validate_preference.
        CheckConstraint(
            # Composite foreign keys are MATCH SIMPLE: an id without its type would skip the
            # check, so each id and its type or mode are set together.
            "(via_point_id IS NULL) = (via_point_type IS NULL)"
            " AND (line_route_id IS NULL) = (line_route_mode IS NULL)"
            " AND (onward_route_id IS NULL) = (onward_route_mode IS NULL)"
            " AND (crossing_location_id IS NULL) = (crossing_location_type IS NULL)"
            " AND (via_point_id IS NULL"
            " OR via_point_type IN ('port', 'rail_terminal'))"
            " AND (line_route_id IS NULL OR line_route_mode = 'ferry')"
            " AND (onward_route_id IS NULL OR onward_route_mode = 'rail')"
            " AND (crossing_location_id IS NULL OR crossing_location_type = 'border_crossing')"
            " AND (via_point_id IS NOT NULL OR crossing_location_id IS NOT NULL)"
            " AND (line_route_id IS NULL OR via_point_id IS NOT NULL)"
            " AND ((onward_mode = 'rail') = (onward_route_id IS NOT NULL))"
            " AND (onward_route_id IS NULL OR via_point_id IS NOT NULL)",
            name="ck_routing_preferences_legs",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until",
            name="ck_routing_preferences_period",
        ),
        Index("ix_routing_preferences_destination", "destination_country", "origin_country"),
        Index("ix_routing_preferences_via_point_id", "via_point_id"),
        Index("ix_routing_preferences_line_route_id", "line_route_id"),
        Index("ix_routing_preferences_onward_route_id", "onward_route_id"),
        Index("ix_routing_preferences_crossing_location_id", "crossing_location_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # NULL = any origin (export rows name FI, import rows the foreign country).
    origin_country: Mapped[str | None] = mapped_column(String(2))
    # Plain ISO codes: the countries table holds road-rule countries only (D84).
    destination_country: Mapped[str] = mapped_column(String(2))
    # Start of the destination postal code; NULL = whole country (reserved for later, D64).
    postal_prefix: Mapped[str | None] = mapped_column(String(10))
    # 1 = preferred; equal priorities are alternatives.
    priority: Mapped[int] = mapped_column(SmallInteger)
    # Port or rail terminal on the foreign side of the sea leg (a port area covers its quays).
    via_point_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    via_point_type: Mapped[str | None] = mapped_column(String(20))
    # Ferry route to suggest; NULL = several routes call at the via point, chosen per departure.
    line_route_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    line_route_mode: Mapped[str | None] = mapped_column(String(10))
    onward_mode: Mapped[str] = mapped_column(
        String(10), server_default=text("'road'"), default=OnwardMode.ROAD.value
    )
    onward_route_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    onward_route_mode: Mapped[str | None] = mapped_column(String(10))
    # Road border crossing on the way (e.g. Svinesund).
    crossing_location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    crossing_location_type: Mapped[str | None] = mapped_column(String(20))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LtlLinehaul(Base):
    """Scheduled LTL trunk run between two terminals (chapter 3B, D96).

    Times are local at each terminal: the cut-off on the departure day at or before the
    departure, arrival as a day offset and a time. The delivery promise is in working days from
    the departure day (holidays of the destination country). A template only: it creates no
    trips (rule 8). No intermediate stops in v1: Central - Tampere - Oulu is two rows.
    """

    __tablename__ = "ltl_linehauls"
    __table_args__ = (
        ForeignKeyConstraint(
            ["origin_terminal_id", "origin_terminal_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_ltl_linehauls_origin_terminal",
        ),
        ForeignKeyConstraint(
            ["destination_terminal_id", "destination_terminal_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_ltl_linehauls_destination_terminal",
        ),
        CheckConstraint(
            "origin_terminal_type = 'terminal' AND destination_terminal_type = 'terminal'"
            " AND origin_terminal_id <> destination_terminal_id",
            name="ck_ltl_linehauls_terminals",
        ),
        # Mirrors domain.routing.validate_linehaul.
        CheckConstraint(
            "cardinality(weekdays) >= 1 AND weekdays <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]",
            name="ck_ltl_linehauls_weekdays",
        ),
        CheckConstraint(
            "cutoff_time <= departure_time"
            " AND arrival_day BETWEEN 0 AND 14"
            " AND (arrival_day > 0 OR arrival_time > departure_time)",
            name="ck_ltl_linehauls_times",
        ),
        CheckConstraint("delivery_days >= 0", name="ck_ltl_linehauls_delivery_days"),
        CheckConstraint(
            "valid_until IS NULL OR valid_from <= valid_until", name="ck_ltl_linehauls_period"
        ),
        Index("ix_ltl_linehauls_origin_terminal_id", "origin_terminal_id"),
        Index("ix_ltl_linehauls_destination_terminal_id", "destination_terminal_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    origin_terminal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    origin_terminal_type: Mapped[str] = mapped_column(
        String(20), server_default=text("'terminal'"), default=LocationType.TERMINAL.value
    )
    destination_terminal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    destination_terminal_type: Mapped[str] = mapped_column(
        String(20), server_default=text("'terminal'"), default=LocationType.TERMINAL.value
    )
    # ISO weekdays of departure (1 = Monday). The CHECK limits the range; duplicates are
    # refused only by domain.routing.validate_linehaul (a CHECK cannot use a subquery).
    weekdays: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    departure_time: Mapped[time] = mapped_column(Time)
    # Last moment to hand over at the origin terminal, local time on the departure day.
    cutoff_time: Mapped[time] = mapped_column(Time)
    arrival_day: Mapped[int] = mapped_column(SmallInteger)
    arrival_time: Mapped[time] = mapped_column(Time)
    # Commercial promise D+n in working days, not the arrival time.
    delivery_days: Mapped[int] = mapped_column(SmallInteger)
    # Thermo linehaul: both terminals have cold storage (D33, checked in the domain).
    temperature_controlled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)  # NULL = until further notice
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Orders (2C-1a: D22, D36, D37, D40, D44, D54, D80, D116, D117, D121-D125, D129-D135).
# No API yet. Triggers (append-only audit_log, immutable holds, draft-only deletion and fixed
# order code and confirmation of orders, no TRUNCATE of audit_log and orders, a grow-only code
# counter, no order hold on a draft or a quote) are in the migration; the models cannot express
# them.

_CONFIRMED_SQL = _sql_list([s.value for s in CONFIRMED_STATES])
_NO_CODE_SQL = _sql_list([s.value for s in NO_CODE_STATES])
_ADR_CLASSES_SQL = _sql_list(ADR_CLASSES)


def _window_checks(prefix: str) -> tuple[CheckConstraint, ...]:
    """Pickup and delivery windows: a time needs its date, and Latest is not before Earliest.

    The window is in the place's local time (D80): a day and an optional clock time, so the
    time columns are `time` without a zone. A date alone reads as 00:00 for Earliest and the end
    of the day for Latest (`TimeBound.sort_key`). "Delivery before pickup" is not a CHECK: each
    window has its own time zone (order_validation).
    """
    return (
        CheckConstraint(
            f"({prefix}_earliest_time IS NULL OR {prefix}_earliest_date IS NOT NULL)"
            f" AND ({prefix}_latest_time IS NULL OR {prefix}_latest_date IS NOT NULL)",
            name=f"ck_orders_{prefix}_time_needs_date",
        ),
        CheckConstraint(
            f"({prefix}_earliest_date, coalesce({prefix}_earliest_time, TIME '00:00'))"
            f" <= ({prefix}_latest_date, coalesce({prefix}_latest_time, TIME '23:59:59.999999'))",
            name=f"ck_orders_{prefix}_window_order",
        ),
    )


class Order(Base):
    """An order (D54): every drive is an order. Chain, code and required fields: domain.order_*.

    A draft may be incomplete: only the customer is required, and the shape CHECKs apply to the
    values that are given. From `open` on (CONFIRMED_STATES) the order code, both places, both
    windows and the delivery time type are required, and a goods order has a load type; the other
    confirmation rules (payer, PO, goods lines) are in `domain.order_validation`. A draft and a
    quote are the only orders that may be deleted (trigger). Windows are local times of the place:
    a date and an optional clock time (D80).
    """

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("order_code", name="uq_orders_order_code"),
        CheckConstraint(in_list("status", OrderStatus), name="ck_orders_status"),
        CheckConstraint(in_list("order_type", OrderType), name="ck_orders_order_type"),
        CheckConstraint(in_list("load_type", LoadType), name="ck_orders_load_type"),
        CheckConstraint(in_list("source", OrderSource), name="ck_orders_source"),
        CheckConstraint(in_list("incoterm_code", Incoterm), name="ck_orders_incoterm_code"),
        CheckConstraint("incoterm_version IN ('2020')", name="ck_orders_incoterm_version"),
        CheckConstraint(
            "incoterm_place IS NULL OR (incoterm_code IS NOT NULL AND btrim(incoterm_place) <> '')",
            name="ck_orders_incoterm_place",
        ),
        CheckConstraint(in_list("goods_category", GoodsCategory), name="ck_orders_goods_category"),
        CheckConstraint(
            "min_internal_height_m IS NULL OR min_internal_height_m > 0",
            name="ck_orders_min_internal_height_m",
        ),
        CheckConstraint(
            in_list("high_value_category", HighValueCategory), name="ck_orders_high_value_category"
        ),
        CheckConstraint(in_list("payer_source", PayerSource), name="ck_orders_payer_source"),
        CheckConstraint(
            "payer_party_customer_id IS NULL OR (payer_customer_id IS NOT NULL"
            " AND payer_party_customer_id <> payer_customer_id)",
            name="ck_orders_payer_party",
        ),
        CheckConstraint(
            in_list("department_source", DepartmentSource), name="ck_orders_department_source"
        ),
        CheckConstraint(
            "(department_id IS NULL) = (department_source IS NULL)",
            name="ck_orders_department_source_given",
        ),
        CheckConstraint(
            in_list("pickup_instruction_visibility", InstructionVisibility),
            name="ck_orders_pickup_instruction_visibility",
        ),
        CheckConstraint(
            in_list("delivery_instruction_visibility", InstructionVisibility),
            name="ck_orders_delivery_instruction_visibility",
        ),
        CheckConstraint(
            in_list("delivery_time_type", TimeType), name="ck_orders_delivery_time_type"
        ),
        # D130: the code exists exactly in the states that had one: not in draft, quote, quoted,
        # received and rejected, in all the others (a cancelled order included).
        CheckConstraint(
            _matches("order_code", ORDER_CODE_PATTERN), name="ck_orders_order_code_format"
        ),
        CheckConstraint(
            f"(order_code IS NULL) = (status IN ({_NO_CODE_SQL}))",
            name="ck_orders_order_code_state",
        ),
        # D54: only a goods order has a load type; a confirmed goods order must have one.
        CheckConstraint(
            "load_type IS NULL OR order_type = 'goods'", name="ck_orders_load_type_goods"
        ),
        CheckConstraint(
            f"order_type <> 'goods' OR load_type IS NOT NULL OR status NOT IN ({_CONFIRMED_SQL})",
            name="ck_orders_load_type_required",
        ),
        *_window_checks("pickup"),
        *_window_checks("delivery"),
        # D80, D82: the structure of the delivery window for its time type, as in
        # domain.time_types.DeliveryTime. Applied once both days are given.
        CheckConstraint(
            "delivery_time_type IS DISTINCT FROM 'FIX' OR delivery_earliest_date IS NULL"
            " OR delivery_latest_date IS NULL"
            " OR (delivery_earliest_date = delivery_latest_date"
            " AND (delivery_earliest_time IS NULL) = (delivery_latest_time IS NULL))",
            name="ck_orders_delivery_fix",
        ),
        CheckConstraint(
            "delivery_time_type IS DISTINCT FROM 'TERMIN' OR delivery_latest_date IS NULL"
            " OR delivery_latest_time IS NOT NULL",
            name="ck_orders_delivery_termin",
        ),
        # D130: from open on, the places, the windows and the delivery time type are required.
        CheckConstraint(
            f"status NOT IN ({_CONFIRMED_SQL}) OR (pickup_location_id IS NOT NULL"
            " AND pickup_earliest_date IS NOT NULL AND pickup_latest_date IS NOT NULL)",
            name="ck_orders_confirmed_pickup",
        ),
        CheckConstraint(
            f"status NOT IN ({_CONFIRMED_SQL}) OR (delivery_location_id IS NOT NULL"
            " AND delivery_earliest_date IS NOT NULL AND delivery_latest_date IS NOT NULL"
            " AND delivery_time_type IS NOT NULL)",
            name="ck_orders_confirmed_delivery",
        ),
        CheckConstraint(
            "declared_value_cents IS NULL OR declared_value_cents >= 0",
            name="ck_orders_declared_value",
        ),
        CheckConstraint(
            "(declared_value_cents IS NULL) = (declared_value_currency IS NULL)",
            name="ck_orders_declared_value_currency_given",
        ),
        CheckConstraint(
            _matches("declared_value_currency", CURRENCY_PATTERN),
            name="ck_orders_declared_value_currency",
        ),
        # D50, D124: a reason exactly in the state that needs it, and never blank.
        CheckConstraint(
            "(status = 'cancelled') = (cancel_reason IS NOT NULL)"
            " AND (cancel_reason IS NULL OR btrim(cancel_reason) <> '')",
            name="ck_orders_cancel_reason",
        ),
        CheckConstraint(
            "(status = 'rejected') = (reject_reason IS NOT NULL)"
            " AND (reject_reason IS NULL OR btrim(reject_reason) <> '')",
            name="ck_orders_reject_reason",
        ),
        # D130: the confirmation time and its snapshot exist from confirmation on.
        CheckConstraint(
            f"(confirmed_at IS NOT NULL) = (status IN ({_CONFIRMED_SQL}))",
            name="ck_orders_confirmed_at_state",
        ),
        CheckConstraint(
            "(confirmed_at IS NULL) = (confirmed_snapshot IS NULL)",
            name="ck_orders_confirmed_snapshot",
        ),
        CheckConstraint(
            "caused_by_order_id IS NULL OR caused_by_order_id <> id",
            name="ck_orders_caused_by_not_self",
        ),
        CheckConstraint(
            "copied_from_order_id IS NULL OR copied_from_order_id <> id",
            name="ck_orders_copied_from_not_self",
        ),
        CheckConstraint(
            "split_from_order_id IS NULL OR split_from_order_id <> id",
            name="ck_orders_split_from_not_self",
        ),
        CheckConstraint(
            _not_blank("customer_reference"), name="ck_orders_customer_reference_not_blank"
        ),
        CheckConstraint(_not_blank("po_number"), name="ck_orders_po_number_not_blank"),
        CheckConstraint(
            _not_blank("pickup_reference"), name="ck_orders_pickup_reference_not_blank"
        ),
        CheckConstraint(
            _not_blank("delivery_reference"), name="ck_orders_delivery_reference_not_blank"
        ),
        Index("ix_orders_status", "status"),
        Index("ix_orders_customer_id", "customer_id"),
        Index("ix_orders_customer_reference", "customer_id", "customer_reference"),
        Index("ix_orders_contact_id", "contact_id"),
        Index("ix_orders_payer_customer_id", "payer_customer_id"),
        Index("ix_orders_payer_party_customer_id", "payer_party_customer_id"),
        Index("ix_orders_department_id", "department_id"),
        Index("ix_orders_shipper_customer_id", "shipper_customer_id"),
        Index("ix_orders_consignee_customer_id", "consignee_customer_id"),
        Index("ix_orders_pickup_location_id", "pickup_location_id"),
        Index("ix_orders_delivery_location_id", "delivery_location_id"),
        Index("ix_orders_pickup_earliest_date", "pickup_earliest_date"),
        Index("ix_orders_caused_by_order_id", "caused_by_order_id"),
        Index("ix_orders_copied_from_order_id", "copied_from_order_id"),
        Index("ix_orders_split_from_order_id", "split_from_order_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # NULL until the order is confirmed or a quote or received order is accepted (D130, D124).
    order_code: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), server_default=OrderStatus.DRAFT.value)
    order_type: Mapped[str] = mapped_column(String(20), server_default=OrderType.GOODS.value)
    # FTL / PTL / LTL; only goods orders (D54); the system suggests, the dispatcher decides.
    load_type: Mapped[str | None] = mapped_column(String(3))
    source: Mapped[str] = mapped_column(String(10), server_default=OrderSource.MANUAL.value)
    # D124: how long a quote (or quoted) order is valid; an expired one is only a warning.
    quote_valid_until: Mapped[date | None] = mapped_column(Date)
    # The ordering customer: the only required value of a draft (D131).
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_orders_customer_id")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("contacts.id", "fk_orders_contact_id")
    )
    # D54, D130: the freight payer (a customer, or the own company for an internal order).
    payer_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_orders_payer_customer_id")
    )
    payer_source: Mapped[str] = mapped_column(
        String(10), server_default=PayerSource.ORDER_RULE.value
    )
    # D142: the party the payer pays for (its paying company was used); NULL = for itself. The
    # freight terms follow the party.
    payer_party_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_orders_payer_party_customer_id")
    )
    # D141: required at confirmation by the domain, not by a CHECK: orders confirmed before it
    # have none. `department_source`: what it follows (customer / user) or manual.
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("departments.id", "fk_orders_department_id")
    )
    department_source: Mapped[str | None] = mapped_column(String(10))
    # T8: the shipper and the consignee as parties, apart from the pickup and delivery places.
    shipper_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_orders_shipper_customer_id")
    )
    consignee_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_orders_consignee_customer_id")
    )
    pickup_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_orders_pickup_location_id")
    )
    delivery_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_orders_delivery_location_id")
    )
    # Pickup and delivery windows (D80): Earliest and Latest as a day and an optional clock time,
    # local time at the place. Pickup is a recommendation; delivery's time type says what binds.
    pickup_earliest_date: Mapped[date | None] = mapped_column(Date)
    pickup_earliest_time: Mapped[time | None] = mapped_column(Time)
    pickup_latest_date: Mapped[date | None] = mapped_column(Date)
    pickup_latest_time: Mapped[time | None] = mapped_column(Time)
    delivery_earliest_date: Mapped[date | None] = mapped_column(Date)
    delivery_earliest_time: Mapped[time | None] = mapped_column(Time)
    delivery_latest_date: Mapped[date | None] = mapped_column(Date)
    delivery_latest_time: Mapped[time | None] = mapped_column(Time)
    delivery_time_type: Mapped[str | None] = mapped_column(String(20))
    customer_reference: Mapped[str | None] = mapped_column(String(100))
    po_number: Mapped[str | None] = mapped_column(String(100))
    # D138: the loading and unloading reference the pickup and delivery places ask for (not the
    # booking number of a time slot, D120); `customer_reference` is the orderer's own reference.
    pickup_reference: Mapped[str | None] = mapped_column(String(100))
    delivery_reference: Mapped[str | None] = mapped_column(String(100))
    # D140: the delivery term, e.g. DAP Hamburg (Incoterms 2020); the freight terms (prepaid /
    # collect) are derived from it and not stored.
    incoterm_code: Mapped[str | None] = mapped_column(String(3))
    incoterm_place: Mapped[str | None] = mapped_column(String(100))
    incoterm_version: Mapped[str] = mapped_column(String(4), server_default="2020")
    goods_category: Mapped[str | None] = mapped_column(String(20))
    # D135: a high-risk goods group (D121); goods_category stays, e.g. alcohol is also food.
    high_value_category: Mapped[str | None] = mapped_column(String(20))
    # D36, D135: requirements for the load unit, named like the load_units columns.
    # I110: the tail lift separately for the pickup and the delivery.
    pickup_tail_lift: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    delivery_tail_lift: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    xl_certified: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    coil_well: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    tir_cable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    top_loading: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D139: the load unit's internal height the goods need; the form's Mega fills in 3.00 (no
    # mega flag, D75). Checked against the load unit when planned onto a trip (2C-2 / phase 5).
    min_internal_height_m: Mapped[Decimal | None] = mapped_column(
        Numeric(4, 2), comment="Internal height the load unit must have, metres (D139)"
    )
    # The customs flag (D48); the customs declarations come later.
    customs_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D121: the declared value of the goods and its currency (both or neither).
    declared_value_cents: Mapped[int | None] = mapped_column(BigInteger)
    declared_value_currency: Mapped[str | None] = mapped_column(String(3))
    note_internal: Mapped[str | None] = mapped_column(Text)
    # For the transport order and the driver's instructions (D99).
    note_carrier: Mapped[str | None] = mapped_column(Text)
    # For the freight exchange (I51; used later).
    note_freight_exchange: Mapped[str | None] = mapped_column(Text)
    pickup_instruction: Mapped[str | None] = mapped_column(Text)
    pickup_instruction_visibility: Mapped[str] = mapped_column(
        String(10), server_default=InstructionVisibility.PRINT.value
    )
    delivery_instruction: Mapped[str | None] = mapped_column(Text)
    delivery_instruction_visibility: Mapped[str] = mapped_column(
        String(10), server_default=InstructionVisibility.PRINT.value
    )
    # I110: the place wants to be told before the delivery arrives.
    delivery_notice_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # D54: the order that caused this one (a wash caused by the previous load). A deleted draft
    # clears the references to it (D131).
    caused_by_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="SET NULL", name="fk_orders_caused_by_order_id"),
    )
    copied_from_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="SET NULL", name="fk_orders_copied_from_order_id"),
    )
    # D22, D135: a partly handled order is split in two and both parts point at the original;
    # the original is never deleted (the logic comes in 2C-2).
    split_from_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("orders.id", "fk_orders_split_from_order_id")
    )
    # D130: when, by whom and with which original values the order was confirmed.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_orders_confirmed_by")
    )
    confirmed_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    reject_reason: Mapped[str | None] = mapped_column(Text)
    # D116 audit columns.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_orders_created_by")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_orders_updated_by")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


def _cascade_fk(column: str, name: str) -> ForeignKey:
    """A child row of an order goes with its order (only a draft or a quote is ever deleted)."""
    return ForeignKey(column, ondelete="CASCADE", name=name)


class OrderLine(Base):
    """A goods line (D130, D135). Every value is optional so that a draft may be incomplete.

    `weight_kg` is the gross weight of the whole line; the dimensions are per package, in
    centimetres. `volume_m3`, `declared_ldm` and `declared_pallet_places` are line totals; the
    declared values override the ones computed from the dimensions (domain.load_metrics).
    """

    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_line_no"),
        # Target of the composite foreign key that ties a dangerous goods row to its own order.
        UniqueConstraint("order_id", "id", name="uq_order_lines_order_id_id"),
        CheckConstraint("line_no >= 1", name="ck_order_lines_line_no"),
        CheckConstraint(in_list("pallet_type", PalletType), name="ck_order_lines_pallet_type"),
        CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_order_lines_quantity"),
        CheckConstraint(
            "inner_quantity IS NULL OR inner_quantity > 0", name="ck_order_lines_inner_quantity"
        ),
        CheckConstraint(
            "(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0)"
            " AND (height_cm IS NULL OR height_cm > 0)",
            name="ck_order_lines_dimensions",
        ),
        CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="ck_order_lines_weight"),
        CheckConstraint("volume_m3 IS NULL OR volume_m3 > 0", name="ck_order_lines_volume"),
        CheckConstraint(
            "declared_ldm IS NULL OR declared_ldm > 0", name="ck_order_lines_declared_ldm"
        ),
        CheckConstraint(
            "declared_pallet_places IS NULL OR declared_pallet_places > 0",
            name="ck_order_lines_declared_pallet_places",
        ),
        CheckConstraint(_not_blank("description"), name="ck_order_lines_description_not_blank"),
        CheckConstraint(_not_blank("package_type"), name="ck_order_lines_package_type_not_blank"),
        CheckConstraint(
            _not_blank("inner_package_type"), name="ck_order_lines_inner_package_type_not_blank"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _cascade_fk("orders.id", "fk_order_lines_order_id")
    )
    line_no: Mapped[int] = mapped_column(SmallInteger)
    description: Mapped[str | None] = mapped_column(Text)
    # Kind of package (pallet, carton, drum, ...) and how many.
    package_type: Mapped[str | None] = mapped_column(String(30))
    quantity: Mapped[int | None] = mapped_column(Integer)
    # T16: a packages-in-package count and type (e.g. 12 cartons on the pallet).
    inner_quantity: Mapped[int | None] = mapped_column(Integer)
    inner_package_type: Mapped[str | None] = mapped_column(String(30))
    pallet_type: Mapped[str | None] = mapped_column(String(10))
    length_cm: Mapped[int | None] = mapped_column(Integer, comment="Per package, centimetres")
    width_cm: Mapped[int | None] = mapped_column(Integer, comment="Per package, centimetres")
    height_cm: Mapped[int | None] = mapped_column(Integer, comment="Per package, centimetres")
    weight_kg: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2), comment="Gross weight of the whole line, kilograms"
    )
    volume_m3: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 3), comment="Volume of the whole line, cubic metres"
    )
    # D135: declared values override the computed ones, e.g. an FTL without dimensions.
    declared_ldm: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), comment="Loading metres of the whole line; overrides the computed value"
    )
    declared_pallet_places: Mapped[int | None] = mapped_column(
        Integer, comment="Pallet places of the whole line; overrides the computed value"
    )
    stackable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    marks: Mapped[str | None] = mapped_column(Text)
    # D110: odour-spreading and odour-sensitive goods, per line.
    odour_emitting: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    odour_sensitive: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class DangerousGood(Base):
    """A dangerous goods row of an order, optionally tied to one of its lines (D44, D46).

    A draft may be incomplete: the UN number and class may be empty, and the shape CHECKs apply to
    the values that are given. What confirmation requires is in domain.order_validation. Class 1
    is allowed in the database; D110 stops it at confirmation. The tunnel code is free text.
    """

    __tablename__ = "dangerous_goods"
    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "order_line_id"],
            ["order_lines.order_id", "order_lines.id"],
            name="fk_dangerous_goods_order_line",
        ),
        CheckConstraint(
            _matches("un_number", UN_NUMBER_PATTERN), name="ck_dangerous_goods_un_number"
        ),
        CheckConstraint(
            f"hazard_class IN ({_ADR_CLASSES_SQL})", name="ck_dangerous_goods_hazard_class"
        ),
        CheckConstraint(
            f"subsidiary_hazards::varchar[] <@ ARRAY[{_ADR_CLASSES_SQL}]::varchar[]",
            name="ck_dangerous_goods_subsidiary_hazards",
        ),
        CheckConstraint(
            in_list("packing_group", PackingGroup), name="ck_dangerous_goods_packing_group"
        ),
        CheckConstraint(
            f"transport_category IN ({', '.join(str(c) for c in TRANSPORT_CATEGORIES)})",
            name="ck_dangerous_goods_transport_category",
        ),
        CheckConstraint(
            in_list("quantity_unit", DangerousQuantityUnit), name="ck_dangerous_goods_quantity_unit"
        ),
        CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_dangerous_goods_quantity"),
        CheckConstraint(
            "package_count IS NULL OR package_count > 0", name="ck_dangerous_goods_package_count"
        ),
        # Limited quantity (LQ) and excepted quantity (EQ) are alternative exemptions.
        CheckConstraint(
            "NOT (limited_quantity AND excepted_quantity)", name="ck_dangerous_goods_lq_eq"
        ),
        CheckConstraint(
            _not_blank("proper_shipping_name"), name="ck_dangerous_goods_name_not_blank"
        ),
        CheckConstraint(
            _not_blank("package_type"), name="ck_dangerous_goods_package_type_not_blank"
        ),
        CheckConstraint(_not_blank("tunnel_code"), name="ck_dangerous_goods_tunnel_code_not_blank"),
        Index("ix_dangerous_goods_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _cascade_fk("orders.id", "fk_dangerous_goods_order_id")
    )
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    un_number: Mapped[str | None] = mapped_column(String(4))
    proper_shipping_name: Mapped[str | None] = mapped_column(String(300))
    hazard_class: Mapped[str | None] = mapped_column(String(3))
    # Subsidiary hazard classes (the secondary warning labels).
    subsidiary_hazards: Mapped[list[str]] = mapped_column(
        ARRAY(String(3)), server_default=text("'{}'::varchar[]")
    )
    packing_group: Mapped[str | None] = mapped_column(String(3))
    package_count: Mapped[int | None] = mapped_column(Integer)
    package_type: Mapped[str | None] = mapped_column(String(50))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    quantity_unit: Mapped[str | None] = mapped_column(String(2))
    # ADR 1.1.3.6 transport category 0-4; empty for limited and excepted quantities.
    transport_category: Mapped[int | None] = mapped_column(SmallInteger)
    # Free text, not tied to the tunnel categories (D46).
    tunnel_code: Mapped[str | None] = mapped_column(String(20))
    environmentally_hazardous: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    limited_quantity: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    excepted_quantity: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class TemperatureRequirement(Base):
    """The only temperature requirement of an order (D121); no row = no requirement.

    A range, a one-sided limit or only a setpoint; at least one of the three. The setpoint is
    required only when instructions are sent to a thermo (D99). No plausibility limits: the
    columns hold what the customer asks.
    """

    __tablename__ = "temperature_requirements"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_temperature_requirements_order_id"),
        CheckConstraint(
            "num_nonnulls(temp_setpoint_c, temp_min_c, temp_max_c) >= 1",
            name="ck_temperature_requirements_any_value",
        ),
        CheckConstraint(
            "temp_min_c IS NULL OR temp_max_c IS NULL OR temp_min_c <= temp_max_c",
            name="ck_temperature_requirements_min_max",
        ),
        CheckConstraint(
            "(temp_min_c IS NULL OR temp_setpoint_c IS NULL OR temp_setpoint_c >= temp_min_c)"
            " AND (temp_max_c IS NULL OR temp_setpoint_c IS NULL OR temp_setpoint_c <= temp_max_c)",
            name="ck_temperature_requirements_setpoint_in_range",
        ),
        CheckConstraint(
            "temp_tolerance_min IS NULL OR temp_tolerance_min >= 0",
            name="ck_temperature_requirements_tolerance",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _cascade_fk("orders.id", "fk_temperature_requirements_order_id")
    )
    temp_setpoint_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    temp_min_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    temp_max_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    # How many minutes a limit may be exceeded before it is a deviation.
    temp_tolerance_min: Mapped[int | None] = mapped_column(Integer)
    precool_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    gdp: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class OrderCodeCounter(Base):
    """The running number of an order code series (D130).

    The next number is reserved with a row lock inside the confirming transaction
    (`db/order_codes.py`), so the series has no gaps: a rollback returns the number. A trigger
    keeps the number from ever decreasing and the row from being deleted.
    """

    __tablename__ = "order_code_counters"
    __table_args__ = (
        CheckConstraint("series ~ '^[A-Z]{2,10}$'", name="ck_order_code_counters_series"),
        CheckConstraint("next_number >= 1", name="ck_order_code_counters_next_number"),
    )

    series: Mapped[str] = mapped_column(String(10), primary_key=True)
    next_number: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    updated_at: Mapped[datetime] = _updated_at()


class AuditLog(Base):
    """Field-level change log (D129). Append-only: triggers refuse UPDATE, DELETE and TRUNCATE.

    The rows are made by `domain.audit` and written in the same transaction as the change.
    `entity_id` has no foreign key, so the rows outlive a deleted draft (D131). `changed_by` is
    NULL for a change made by the system. Of old_value / new_value, a JSON null means "no value";
    SQL NULL means "not applicable" (a create has no old value, a delete no new one).
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint(in_list("entity_type", AuditEntityType), name="ck_audit_log_entity_type"),
        CheckConstraint(in_list("action", AuditAction), name="ck_audit_log_action"),
        CheckConstraint(
            "(action = 'update' AND field IS NOT NULL AND old_value IS NOT NULL"
            " AND new_value IS NOT NULL)"
            " OR (action = 'create' AND field IS NULL AND old_value IS NULL"
            " AND new_value IS NOT NULL)"
            " OR (action = 'delete' AND field IS NULL AND old_value IS NOT NULL"
            " AND new_value IS NULL)",
            name="ck_audit_log_shape",
        ),
        CheckConstraint(_not_blank("reason"), name="ck_audit_log_reason_not_blank"),
        Index("ix_audit_log_entity", "entity_type", "entity_id", "changed_at"),
        # D138: an order's history finds the rows of its lines, dangerous goods and temperature
        # requirement, removed ones included, by the order id in their create and delete values.
        Index("ix_audit_log_new_order_id", text("(new_value ->> 'order_id')")),
        Index("ix_audit_log_old_order_id", text("(old_value ->> 'order_id')")),
        Index("ix_audit_log_request_id", "request_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(10))
    field: Mapped[str | None] = mapped_column(String(100))
    old_value: Mapped[Any | None] = mapped_column(JSONB)
    new_value: Mapped[Any | None] = mapped_column(JSONB)
    # Why, for a change that needs a reason (D141).
    reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_audit_log_changed_by")
    )
    changed_at: Mapped[datetime] = _created_at()
    # The changes of one save share a request id.
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class Hold(Base):
    """A hold (D117, D125): stops planning, execution or invoicing until released with a reason.

    Exactly one target: customer, carrier, order, trip or job (the invoice comes in 2C-3, with
    this CHECK widened). A hold is never deleted or edited, only released (trigger): the
    `released_*` columns and the comment may change once. The system may set a hold but never
    releases one (rule 8). Inheritance to orders is computed (domain.holds), not stored.
    """

    __tablename__ = "holds"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(customer_id, carrier_id, order_id, trip_id, job_id) = 1",
            name="ck_holds_one_target",
        ),
        CheckConstraint(in_list("hold_type", HoldType), name="ck_holds_hold_type"),
        CheckConstraint(in_list("category", HoldCategory), name="ck_holds_category"),
        CheckConstraint(in_list("source", HoldSource), name="ck_holds_source"),
        CheckConstraint("btrim(reason) <> ''", name="ck_holds_reason_not_blank"),
        # A hand-made hold names the person who set it.
        CheckConstraint(
            "source <> 'manual' OR created_by IS NOT NULL", name="ck_holds_manual_creator"
        ),
        # A release is complete (person, time, reason) or absent.
        CheckConstraint(
            "(released_at IS NULL) = (released_by IS NULL)"
            " AND (released_at IS NULL) = (release_reason IS NULL)",
            name="ck_holds_release_complete",
        ),
        CheckConstraint(
            "release_reason IS NULL OR btrim(release_reason) <> ''",
            name="ck_holds_release_reason_not_blank",
        ),
        Index("ix_holds_customer_id", "customer_id"),
        Index("ix_holds_carrier_id", "carrier_id"),
        Index("ix_holds_order_id", "order_id"),
        Index("ix_holds_trip_id", "trip_id"),
        Index("ix_holds_job_id", "job_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("customers.id", "fk_holds_customer_id")
    )
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_holds_carrier_id")
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("orders.id", "fk_holds_order_id")
    )
    trip_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("trips.id", "fk_holds_trip_id")
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("jobs.id", "fk_holds_job_id")
    )
    hold_type: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), server_default=HoldSource.MANUAL.value)
    # The row that caused a system hold (a deviation or a customs event); no foreign key, since
    # those tables come later and differ per source.
    source_ref: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_holds_created_by")
    )
    created_at: Mapped[datetime] = _created_at()
    released_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_holds_released_by")
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)


# --- Trips, Nodes, legs and Jobs (2C-2a-1; D13, D53-D55, D71, D78, D133, D134, D146, D151)


class TripCodeCounter(Base):
    """The running number of the trip code series (D146), like `order_code_counters`: reserved
    with a row lock (`db/trip_codes.py`); a trigger keeps it from decreasing or going away."""

    __tablename__ = "trip_code_counters"
    __table_args__ = (
        CheckConstraint("series ~ '^[A-Z]{2,10}$'", name="ck_trip_code_counters_series"),
        CheckConstraint("next_number >= 1", name="ck_trip_code_counters_next_number"),
    )

    series: Mapped[str] = mapped_column(String(10), primary_key=True)
    next_number: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    updated_at: Mapped[datetime] = _updated_at()


class RoundTrip(Base):
    """One load unit's round from its home terminal and back (D86, D134). Totals are computed
    from its trips."""

    __tablename__ = "round_trips"
    __table_args__ = (
        ForeignKeyConstraint(
            ["home_terminal_id", "home_terminal_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_round_trips_home_terminal",
        ),
        # The target of the trips' foreign key: a trip and its round trip share the load unit.
        UniqueConstraint("id", "load_unit_id", name="uq_round_trips_id_load_unit_id"),
        CheckConstraint("home_terminal_type = 'terminal'", name="ck_round_trips_home_terminal"),
        CheckConstraint(in_list("status", RoundTripStatus), name="ck_round_trips_status"),
        CheckConstraint("ended_on IS NULL OR started_on <= ended_on", name="ck_round_trips_period"),
        CheckConstraint(
            "status <> 'closed' OR ended_on IS NOT NULL", name="ck_round_trips_closed_end"
        ),
        Index("ix_round_trips_load_unit_id", "load_unit_id"),
        Index("ix_round_trips_home_terminal_id", "home_terminal_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    load_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("load_units.id", "fk_round_trips_load_unit_id")
    )
    home_terminal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    home_terminal_type: Mapped[str] = mapped_column(String(20), server_default=text("'terminal'"))
    started_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), server_default=RoundTripStatus.OPEN.value)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


_TRIP_CODE_SQL = _sql_list([s.value for s in TRIP_CODE_STATES])
_TRIP_NO_CODE_SQL = _sql_list([s.value for s in TRIP_NO_CODE_STATES])


class Trip(Base):
    """A trip follows its load unit (D14, D55, D60). Its Nodes come through its legs
    (`leg_trips`, D71); chain, states and code: domain.trip_chain, trip_states, trip_codes.

    The person in charge, the free space and the equipment chains are derived, not stored (D52,
    D119, D144). Versions and correction mode (D97) come in 2C-2a-3.
    """

    __tablename__ = "trips"
    __table_args__ = (
        UniqueConstraint("trip_code", name="uq_trips_trip_code"),
        ForeignKeyConstraint(
            ["round_trip_id", "load_unit_id"],
            ["round_trips.id", "round_trips.load_unit_id"],
            ondelete="RESTRICT",
            name="fk_trips_round_trip_id",
        ),
        CheckConstraint(in_list("status", TripStatus), name="ck_trips_status"),
        CheckConstraint(_matches("trip_code", TRIP_CODE_PATTERN), name="ck_trips_trip_code_format"),
        # D146: from the first confirmation on. A cancelled trip has a code only if it was
        # confirmed before.
        CheckConstraint(
            f"(status NOT IN ({_TRIP_CODE_SQL}) OR trip_code IS NOT NULL)"
            f" AND (status NOT IN ({_TRIP_NO_CODE_SQL}) OR trip_code IS NULL)",
            name="ck_trips_trip_code_state",
        ),
        CheckConstraint(
            "(confirmed_at IS NULL) = (trip_code IS NULL)", name="ck_trips_confirmed_at"
        ),
        CheckConstraint(
            "round_trip_id IS NULL OR load_unit_id IS NOT NULL", name="ck_trips_round_trip_unit"
        ),
        CheckConstraint(in_list("round_trip_role", RoundTripRole), name="ck_trips_round_trip_role"),
        CheckConstraint(
            "round_trip_role IS NULL OR round_trip_id IS NOT NULL",
            name="ck_trips_round_trip_role_given",
        ),
        CheckConstraint(
            "cancel_reason IS NULL OR (status = 'cancelled' AND btrim(cancel_reason) <> '')",
            name="ck_trips_cancel_reason",
        ),
        CheckConstraint(
            "(financially_closed_at IS NULL) = (financially_closed_by IS NULL)",
            name="ck_trips_financially_closed",
        ),
        Index("ix_trips_status", "status"),
        Index("ix_trips_load_unit_id", "load_unit_id"),
        Index("ix_trips_round_trip_id", "round_trip_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    trip_code: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), server_default=TripStatus.DRAFT.value)
    # NULL in a draft (D52) and on a tractor transfer (domain.trip_states.planning_blocks).
    load_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("load_units.id", "fk_trips_load_unit_id")
    )
    round_trip_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    round_trip_role: Mapped[str | None] = mapped_column(String(12))
    # The first confirmation (D146).
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trips_confirmed_by")
    )
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    # D132: apart from the operational state; the system suggests, a person closes.
    financially_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    financially_closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trips_financially_closed_by")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trips_created_by")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trips_updated_by")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


_LOCKED_JOB_SQL = _sql_list([s.value for s in LOCKED_JOB_STATES])


class Job(Base):
    """The work of one truck (D78); it reaches its trips through the legs, so it has no trip.

    The `locked_*` columns are what a confirmed Job keeps (D98, D151): the carrier's marker, the
    truck's registration and the contract rate; the agreed price is a spot Job's. A contract Job
    without a rate is only a warning, so both rate columns may be NULL.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(in_list("status", JobStatus), name="ck_jobs_status"),
        CheckConstraint(in_list("locked_marker", CarrierMarker), name="ck_jobs_locked_marker"),
        CheckConstraint(
            "agreed_price_cents IS NULL OR agreed_price_cents >= 0", name="ck_jobs_agreed_price"
        ),
        CheckConstraint(
            "(locked_km_price_e4 IS NULL) = (locked_minimum_charge_cents IS NULL)"
            " AND (locked_km_price_e4 IS NULL OR (locked_km_price_e4 >= 0"
            " AND locked_minimum_charge_cents >= 0 AND locked_marker IS NOT NULL"
            " AND locked_marker = 'contract'))",
            name="ck_jobs_locked_rate",
        ),
        CheckConstraint(
            "(price_locked_at IS NULL) = (locked_marker IS NULL)"
            " AND (locked_marker IS NULL"
            " OR (locked_marker = 'spot') = (agreed_price_cents IS NOT NULL))"
            " AND (locked_truck_registration IS NULL OR price_locked_at IS NOT NULL)",
            name="ck_jobs_price_lock",
        ),
        CheckConstraint(
            f"status NOT IN ({_LOCKED_JOB_SQL}) OR price_locked_at IS NOT NULL",
            name="ck_jobs_price_locked_state",
        ),
        CheckConstraint(
            f"status IN ({_LOCKED_JOB_SQL}, 'cancelled') OR price_locked_at IS NULL",
            name="ck_jobs_price_not_locked_early",
        ),
        CheckConstraint(
            "cancel_reason IS NULL OR (status = 'cancelled' AND btrim(cancel_reason) <> '')",
            name="ck_jobs_cancel_reason",
        ),
        CheckConstraint(
            "status IN ('open', 'cancelled') OR carrier_id IS NOT NULL",
            name="ck_jobs_carrier_assigned",
        ),
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_truck_id", "truck_id"),
        Index("ix_jobs_carrier_id", "carrier_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    status: Mapped[str] = mapped_column(String(15), server_default=JobStatus.OPEN.value)
    # NULL until assigned; a subcontractor's truck may stay unknown (D20, domain.jobs).
    truck_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("trucks.id", "fk_jobs_truck_id")
    )
    # The Job's own carrier: a truck may later move to another carrier.
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("carriers.id", "fk_jobs_carrier_id")
    )
    agreed_price_cents: Mapped[int | None] = mapped_column(BigInteger)
    price_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_marker: Mapped[str | None] = mapped_column(String(10))
    locked_truck_registration: Mapped[str | None] = mapped_column(String(30))
    locked_km_price_e4: Mapped[int | None] = mapped_column(BigInteger)
    locked_minimum_charge_cents: Mapped[int | None] = mapped_column(BigInteger)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_jobs_created_by")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_jobs_updated_by")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Node(Base):
    """One physical stop (D13, D71): it has no trip of its own; trips share it through legs.

    The orders' windows and time types stay on the orders and the booked time is in
    `node_appointments` (D120). The advance notice (D99) concerns the place; what concerns one
    trailer is in `node_trips`, since several may be handled at one stop. The pinning of a start
    (D144) comes in 2C-2a-3.
    """

    __tablename__ = "nodes"
    __table_args__ = (
        CheckConstraint(in_list("node_type", NodeType), name="ck_nodes_node_type"),
        CheckConstraint(in_list("handling_mode", HandlingMode), name="ck_nodes_handling_mode"),
        CheckConstraint(
            f"activities <@ ARRAY[{_sql_list([a.value for a in NodeActivity])}]::varchar[]",
            name="ck_nodes_activities",
        ),
        *(
            CheckConstraint(
                f"{kind}_arrival_at IS NULL OR {kind}_departure_at IS NULL"
                f" OR {kind}_arrival_at <= {kind}_departure_at",
                name=f"ck_nodes_{kind}_times",
            )
            for kind in ("planned", "estimated", "actual")
        ),
        CheckConstraint(
            "planned_handling_minutes IS NULL OR planned_handling_minutes >= 0",
            name="ck_nodes_planned_handling_minutes",
        ),
        CheckConstraint(in_list("notice_channel", NoticeChannel), name="ck_nodes_notice_channel"),
        # A number or a moment without a channel tells nothing; a missing number is a warning
        # when the instructions are sent (D99), so it is not required here.
        CheckConstraint(
            "notice_channel IS NOT NULL OR (notice_phone IS NULL AND notice_when IS NULL)",
            name="ck_nodes_notice_channel_given",
        ),
        CheckConstraint(_not_blank("notice_phone"), name="ck_nodes_notice_phone_not_blank"),
        CheckConstraint(_not_blank("notice_when"), name="ck_nodes_notice_when_not_blank"),
        Index("ix_nodes_location_id", "location_id"),
        Index("ix_nodes_planned_arrival_at", "planned_arrival_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    node_type: Mapped[str] = mapped_column(String(20))
    # NULL only for a start whose place is computed from the equipment's chain (D144).
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("locations.id", "fk_nodes_location_id")
    )
    activities: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=text("'{}'::varchar[]"), default=list
    )
    handling_mode: Mapped[str | None] = mapped_column(String(10))
    planned_arrival_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    planned_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_arrival_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_arrival_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # For the whole stop; an order's own share is on `order_nodes`.
    planned_handling_minutes: Mapped[int | None] = mapped_column(Integer)
    # D99. The advance notice to the place, e.g. a call when leaving the port.
    notice_channel: Mapped[str | None] = mapped_column(String(10))
    notice_phone: Mapped[str | None] = mapped_column(String(30))
    notice_when: Mapped[str | None] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class NodeTrip(Base):
    """The driver's instructions for one trailer at a Node (D71, D99): the trip tells which load
    unit it is, also when an empty one is left and a loaded one fetched at the same stop."""

    __tablename__ = "node_trips"
    __table_args__ = (
        CheckConstraint(_not_blank("parking_spot"), name="ck_node_trips_parking_spot_not_blank"),
        Index("ix_node_trips_trip_id", "trip_id"),
    )

    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_node_trips_node_id"), primary_key=True
    )
    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("trips.id", "fk_node_trips_trip_id"), primary_key=True
    )
    # Where in the port, terminal or yard the trailer is fetched or left. The return place of an
    # empty trailer is the Node where it is dropped, so it needs no field of its own.
    parking_spot: Mapped[str | None] = mapped_column(String(100))
    # At coupling. A trailer has one cooling unit (D76), so this is not per compartment.
    cooling_unit_on: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class NodeTripTemperature(Base):
    """The temperatures of one compartment of the trailer at a Node (D76, D99): front -20, rear
    +5. A missing setpoint is read from the orders in the compartment (D121)."""

    __tablename__ = "node_trip_temperatures"
    __table_args__ = (
        ForeignKeyConstraint(
            ["node_id", "trip_id"],
            ["node_trips.node_id", "node_trips.trip_id"],
            ondelete="RESTRICT",
            name="fk_node_trip_temperatures_node_trip",
        ),
        CheckConstraint("compartment_number >= 1", name="ck_node_trip_temperatures_compartment"),
        CheckConstraint(
            "num_nonnulls(temp_setpoint_c, loading_temp_max_c) > 0",
            name="ck_node_trip_temperatures_given",
        ),
    )

    node_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # As on `order_nodes`: a trailer with one compartment has number 1.
    compartment_number: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False
    )
    temp_setpoint_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    # The warmest the goods may be when loaded.
    loading_temp_max_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Leg(Base):
    """The movement between two consecutive Nodes (D13). km and driving time count once, however
    many trips share the leg (D55). The drive type is derived (domain.km_types); only the
    planner's override and its reason are stored (D133).
    """

    __tablename__ = "legs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["via_location_id", "via_location_type"],
            ["locations.id", "locations.type"],
            ondelete="RESTRICT",
            name="fk_legs_via_location_id",
        ),
        # Deferrable, so that legs can be reordered in one transaction.
        UniqueConstraint(
            "job_id",
            "job_sequence",
            name="uq_legs_job_id_job_sequence",
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint("from_node_id <> to_node_id", name="ck_legs_two_nodes"),
        CheckConstraint(
            "departed_at IS NULL OR arrived_at IS NULL OR departed_at <= arrived_at",
            name="ck_legs_actual_times",
        ),
        CheckConstraint(in_list("mode", TravelMode), name="ck_legs_mode"),
        CheckConstraint(in_list("purpose", LegPurpose), name="ck_legs_purpose"),
        # D63: rail carries load units without a truck.
        CheckConstraint("mode <> 'rail' OR job_id IS NULL", name="ck_legs_rail_without_job"),
        CheckConstraint(
            "(job_id IS NULL) = (job_sequence IS NULL)"
            " AND (job_sequence IS NULL OR job_sequence >= 1)",
            name="ck_legs_job_sequence",
        ),
        CheckConstraint(
            in_list("drive_type_override", DriveType), name="ck_legs_drive_type_override"
        ),
        CheckConstraint(
            "(drive_type_override IS NULL) = (drive_type_override_reason IS NULL)"
            " AND (drive_type_override IS NULL OR (mode = 'road'"
            " AND drive_type_override <> 'solo' AND btrim(drive_type_override_reason) <> ''))",
            name="ck_legs_drive_type_override_reason",
        ),
        CheckConstraint(in_list("planned_km_source", KmSource), name="ck_legs_planned_km_source"),
        # Missing km are unknown, not zero (D133), and planned km always tell their source.
        CheckConstraint(
            "(planned_km IS NULL) = (planned_km_source IS NULL)"
            " AND (planned_km IS NULL OR planned_km >= 0)"
            " AND (actual_km IS NULL OR actual_km >= 0)",
            name="ck_legs_km",
        ),
        CheckConstraint(
            "driving_minutes IS NULL OR (driving_minutes >= 0"
            " AND (mode = 'road' OR driving_minutes = 0))",
            name="ck_legs_driving_minutes",
        ),
        CheckConstraint(
            "(via_location_id IS NULL) = (via_location_type IS NULL)"
            " AND (via_location_id IS NULL"
            " OR (mode = 'road' AND via_location_type = 'border_crossing'))",
            name="ck_legs_via_location",
        ),
        Index("ix_legs_from_node_id", "from_node_id"),
        Index("ix_legs_to_node_id", "to_node_id"),
        Index("ix_legs_dolly_id", "dolly_id"),
        Index("ix_legs_via_location_id", "via_location_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    from_node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_legs_from_node_id")
    )
    to_node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_legs_to_node_id")
    )
    mode: Mapped[str] = mapped_column(String(10), server_default=TravelMode.ROAD.value)
    # NULL = not given to a truck yet, or a load unit travelling without one (ferry, rail).
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("jobs.id", "fk_legs_job_id")
    )
    # The leg's place in the truck's own order.
    job_sequence: Mapped[int | None] = mapped_column(Integer)
    purpose: Mapped[str | None] = mapped_column(String(20))
    drive_type_override: Mapped[str | None] = mapped_column(String(20))
    drive_type_override_reason: Mapped[str | None] = mapped_column(Text)
    planned_km: Mapped[Decimal | None] = mapped_column(Numeric(7, 1))
    planned_km_source: Mapped[str | None] = mapped_column(String(10))
    actual_km: Mapped[Decimal | None] = mapped_column(Numeric(7, 1))
    # This movement's own departure and arrival. A Node's actual times cannot tell which of the
    # legs meeting there is driven: at a driver swap one tractor leaves and another waits (D18).
    departed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Driving only, without breaks; 0 on a ferry or a train.
    driving_minutes: Mapped[int | None] = mapped_column(Integer)
    # D61: the dolly is coupled to a leg.
    dolly_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("dollies.id", "fk_legs_dolly_id")
    )
    # D92: the road border crossing driven through without a stop.
    via_location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    via_location_type: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class LegTrip(Base):
    """A leg on a trip (D55). `load_unit_attached` = the trip's load unit is on the leg; false
    for driving to fetch it or away from it (D17)."""

    __tablename__ = "leg_trips"
    __table_args__ = (
        UniqueConstraint(
            "trip_id",
            "sequence",
            name="uq_leg_trips_trip_id_sequence",
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint("sequence >= 1", name="ck_leg_trips_sequence"),
    )

    leg_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("legs.id", "fk_leg_trips_leg_id"), primary_key=True
    )
    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("trips.id", "fk_leg_trips_trip_id"), primary_key=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    load_unit_attached: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()


class OrderNode(Base):
    """An order handled at a Node for one trip. The trip tells which load unit it concerns when
    several trips share the Node (D71): a combination, or a cross dock."""

    __tablename__ = "order_nodes"
    __table_args__ = (
        UniqueConstraint(
            "node_id", "trip_id", "order_id", "action", name="uq_order_nodes_node_trip_order"
        ),
        UniqueConstraint(
            "node_id",
            "sequence",
            name="uq_order_nodes_node_id_sequence",
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint(in_list("action", OrderAction), name="ck_order_nodes_action"),
        CheckConstraint("sequence >= 1", name="ck_order_nodes_sequence"),
        CheckConstraint(
            "handling_minutes IS NULL OR handling_minutes >= 0",
            name="ck_order_nodes_handling_minutes",
        ),
        CheckConstraint(
            "compartment_number IS NULL OR compartment_number >= 1",
            name="ck_order_nodes_compartment_number",
        ),
        CheckConstraint(
            _not_blank("loading_position"), name="ck_order_nodes_loading_position_not_blank"
        ),
        Index("ix_order_nodes_order_id", "order_id"),
        Index("ix_order_nodes_trip_id", "trip_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("orders.id", "fk_order_nodes_order_id")
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_order_nodes_node_id")
    )
    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("trips.id", "fk_order_nodes_trip_id")
    )
    action: Mapped[str] = mapped_column(String(10))
    # The order of handling within the Node, over all its trips.
    sequence: Mapped[int] = mapped_column(Integer)
    # The order's own share of the stop, so that every unloading has its start and end.
    handling_minutes: Mapped[int | None] = mapped_column(Integer)
    loading_position: Mapped[str | None] = mapped_column(String(50))
    # The compartment of a thermo load unit (D41).
    compartment_number: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class JobDriver(Base):
    """A driver's period in a Job (D78): changing the driver does not make a new Job. One at a
    time in v1 (D21). A subcontractor's unnamed driver has no row (D20)."""

    __tablename__ = "job_drivers"
    __table_args__ = (
        CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR starts_at < ends_at",
            name="ck_job_drivers_period",
        ),
        ExcludeConstraint(
            ("job_id", "="),
            (text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            using="gist",
            name="ex_job_drivers_no_overlap",
        ),
        Index("ix_job_drivers_job_id", "job_id"),
        Index("ix_job_drivers_driver_id", "driver_id"),
        Index("ix_job_drivers_change_node_id", "change_node_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("jobs.id", "fk_job_drivers_job_id")
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("drivers.id", "fk_job_drivers_driver_id")
    )
    # NULL = from the Job's start / to its end.
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The Node where this driver takes over from the one before.
    change_node_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_job_drivers_change_node_id")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


# --- Events, responsibility and bookings (2C-2a-2; D16, D59, D82, D118-D120, D151)

_COUNTED_SQL = _sql_list(sorted(t.value for t in COUNTED_TYPES))


class HandlingEvent(Base):
    """What was done to an order at a Node (D16, D41, D118). Append-only (triggers): a wrong event
    is reversed by a counter entry, `reversal_of_id` (rule 9). The planned time is the Node's.

    An event needs its planned handling (`order_nodes`) when it is recorded, and that row is
    neither removed nor moved while an event that is not reversed stands on it (triggers).
    """

    __tablename__ = "handling_events"
    __table_args__ = (
        UniqueConstraint("reversal_of_id", name="uq_handling_events_reversal_of_id"),
        CheckConstraint(
            in_list("event_type", HandlingEventType), name="ck_handling_events_event_type"
        ),
        CheckConstraint(in_list("source", HandlingSource), name="ck_handling_events_source"),
        CheckConstraint(
            "(source = 'derived') = (cardinality(derived_from_ids) > 0)",
            name="ck_handling_events_derived_from",
        ),
        CheckConstraint(
            "source <> 'manual' OR created_by IS NOT NULL",
            name="ck_handling_events_manual_creator",
        ),
        # A person who reverses an event says why.
        CheckConstraint(
            "reversal_of_id IS NULL OR source = 'derived' OR note IS NOT NULL",
            name="ck_handling_events_reversal_reason",
        ),
        CheckConstraint(_not_blank("note"), name="ck_handling_events_note_not_blank"),
        CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_handling_events_quantity"),
        CheckConstraint(
            f"event_type IN ({_COUNTED_SQL}) OR num_nonnulls(quantity, pallet_type,"
            " pallets_exchanged, pallets_not_exchanged) = 0",
            name="ck_handling_events_counts_when_moved",
        ),
        CheckConstraint(in_list("pallet_type", PalletType), name="ck_handling_events_pallet_type"),
        CheckConstraint(
            "(pallets_exchanged IS NULL OR pallets_exchanged >= 0)"
            " AND (pallets_not_exchanged IS NULL OR pallets_not_exchanged >= 0)"
            " AND (num_nonnulls(pallets_exchanged, pallets_not_exchanged) = 0"
            " OR pallet_type IS NOT NULL)",
            name="ck_handling_events_pallets",
        ),
        Index("ix_handling_events_order_id", "order_id"),
        Index("ix_handling_events_node_id", "node_id"),
        Index("ix_handling_events_trip_id", "trip_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("orders.id", "fk_handling_events_order_id")
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_handling_events_node_id")
    )
    # The trip tells the load unit when several trips share the Node (D71).
    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("trips.id", "fk_handling_events_trip_id")
    )
    event_type: Mapped[str] = mapped_column(String(20))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Packages handled; NULL = the whole order.
    quantity: Mapped[int | None] = mapped_column(Integer)
    # D59: pallets swapped, and those owed.
    pallet_type: Mapped[str | None] = mapped_column(String(20))
    pallets_exchanged: Mapped[int | None] = mapped_column(Integer)
    pallets_not_exchanged: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10), server_default=HandlingSource.MANUAL.value)
    # The events a derived one follows from; for a derived reversal, the reversals that caused it.
    # An array and not a link table: events are never removed, so the ids stay valid, and a CHECK
    # can require them (D118 left the choice to this revision).
    derived_from_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default=text("'{}'::uuid[]"), default=list
    )
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("handling_events.id", "fk_handling_events_reversal_of_id")
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_handling_events_created_by")
    )
    created_at: Mapped[datetime] = _created_at()


class TripResponsibility(Base):
    """A person's period of responsibility for a trip (D119): at most one is open. A closed period
    does not change; the periods go only with a deleted draft trip (triggers)."""

    __tablename__ = "trip_responsibilities"
    __table_args__ = (
        CheckConstraint(
            in_list("end_reason", ResponsibilityEnd), name="ck_trip_responsibilities_end_reason"
        ),
        CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL) AND (ended_at IS NULL) = (ended_by IS NULL)",
            name="ck_trip_responsibilities_end_complete",
        ),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_trip_responsibilities_period"
        ),
        Index(
            "uq_trip_responsibilities_open",
            "trip_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index("ix_trip_responsibilities_trip_id", "trip_id"),
        # "My trips" (I2) reads the open periods of one person.
        Index("ix_trip_responsibilities_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _cascade_fk("trips.id", "fk_trip_responsibilities_trip_id")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trip_responsibilities_user_id")
    )
    started_at: Mapped[datetime] = _created_at()
    # Someone else when another planner gives the trip to the user.
    started_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trip_responsibilities_started_by")
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_trip_responsibilities_ended_by")
    )
    end_reason: Mapped[str | None] = mapped_column(String(20))


class NodeAppointment(Base):
    """A booked time slot at a Node (D120). At most one is booked. A move is a new row that points
    at the old one (`replaces_id`): the old booking stays in force until the new one is confirmed
    and is then cancelled with a reason. So beside the booked row there may be one request, and
    only one that replaces it. Never deleted, and a cancelled row or a booked slot does not
    change (triggers)."""

    __tablename__ = "node_appointments"
    __table_args__ = (
        CheckConstraint(in_list("status", AppointmentStatus), name="ck_node_appointments_status"),
        CheckConstraint(
            in_list("channel", AppointmentChannel), name="ck_node_appointments_channel"
        ),
        CheckConstraint(
            "(slot_start IS NULL) = (slot_end IS NULL)"
            " AND (slot_start IS NULL OR slot_start <= slot_end)",
            name="ck_node_appointments_slot",
        ),
        CheckConstraint(
            "status <> 'booked' OR (slot_start IS NOT NULL AND booking_ref IS NOT NULL)",
            name="ck_node_appointments_booked",
        ),
        CheckConstraint(_not_blank("booking_ref"), name="ck_node_appointments_booking_ref"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)"
            " AND (cancelled_at IS NULL) = (cancelled_by IS NULL)"
            " AND (cancelled_at IS NULL) = (cancel_reason IS NULL)",
            name="ck_node_appointments_cancel_complete",
        ),
        CheckConstraint(_not_blank("cancel_reason"), name="ck_node_appointments_cancel_reason"),
        CheckConstraint("replaces_id <> id", name="ck_node_appointments_replaces_other"),
        *(
            Index(
                f"uq_node_appointments_{status}",
                "node_id",
                unique=True,
                postgresql_where=text(f"status = '{status}'"),
            )
            for status in (AppointmentStatus.BOOKED.value, AppointmentStatus.REQUESTED.value)
        ),
        Index("ix_node_appointments_node_id", "node_id"),
        Index("ix_node_appointments_replaces_id", "replaces_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("nodes.id", "fk_node_appointments_node_id")
    )
    # The booking this one moves.
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("node_appointments.id", "fk_node_appointments_replaces_id")
    )
    status: Mapped[str] = mapped_column(
        String(10), server_default=AppointmentStatus.REQUESTED.value
    )
    # The wished slot while requested, if any.
    slot_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    slot_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The number the driver gives at the gate.
    booking_ref: Mapped[str | None] = mapped_column(String(100))
    channel: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_node_appointments_created_by")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), _fk("users.id", "fk_node_appointments_cancelled_by")
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
