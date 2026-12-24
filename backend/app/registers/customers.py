"""The customer register and the customers' sites (D122, D141, D142, D148).

Every signed-in role reads. Admins and planners add and edit; only admins change a credit limit
or the own company's row, and archive or restore a customer. Planners archive sites too. A viewer
does not see the credit limit: the answer says it is hidden (`credit_limit_visible`). Rows
are archived, not deleted (D72). Every change goes to `audit_log` in the same transaction (D129).

A change of a customer never changes an order: the payer, the department and the terms of an
order are its own (D141, D142).

Duplicates: a new customer or site that looks like an existing one, and an existing one whose
name, address, business ID or VAT ID changes so, is refused with 409 and the likely duplicates;
sending the same body with their ids in `accepted_duplicates` saves it anyway.
Exactly the same name is always refused (it is unique in the database).

Codes in `detail`: 403 `credit_limit_admin_only`, `own_company_admin_only`; 409 `row_archived`,
`own_company`, `customer_archived`; 409 with a `DuplicateProblem`; 422 `department_inactive`,
`invoice_customer_inactive`, `invoice_customer_self`, `invoice_customer_own_company`,
`invoice_customer_is_own_company`, `customer_inactive`; 422 with a list of fields,
each with a stable `type`.
"""

import unicodedata
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, NoReturn, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.auth.deps import AuthContext
from app.registers.editing import (
    AdminDep,
    ArchiveState,
    Coordinate,
    EditorDep,
    Length,
    ReaderDep,
    SessionDep,
    Text20,
    Text64,
    Text100,
    Text200,
    Text500,
    _commit,
    _merge,
    _no_control_chars,
    _not_archived,
    _utc,
    _validated,
)
from app.registers.router import (
    IncludeArchivedQuery,
    LimitQuery,
    OffsetQuery,
    Page,
    SearchQuery,
    _count,
)
from db.audit_log import write_audit
from db.models import Country, Customer, Department, Location
from domain.audit import AuditEntityType, AuditEntry, create_entry, new_request_id, update_entries
from domain.countries import only_time_zone
from domain.duplicates import DuplicateReason, Party, find_duplicates, unseen
from domain.listing import DEFAULT_LIMIT, LIKE_ESCAPE, like_pattern
from domain.locations import (
    LocationType,
    validate_postal_code,
    validate_site_features,
    validate_timezone,
)
from domain.money import cents_to_decimal, decimal_to_cents
from domain.parties import (
    CustomerType,
    validate_billing_address,
    validate_eori,
    validate_name,
    validate_vat_id,
)
from domain.registers import archive
from domain.roles import Role
from domain.time_types import TimeType

router = APIRouter(tags=["registers"])

COUNTRY_PATTERN = "^[A-Z]{2}$"


# --- field rules: the domain's validators with a stable error `type` for the UI


def _coded(code: str, rule: Callable[[str], str]) -> Callable[[str], str]:
    def check(value: str) -> str:
        try:
            return rule(value)
        except ValueError as error:
            raise PydanticCustomError(code, "{reason}", {"reason": str(error)}) from error

    return check


def _multiline(value: str) -> str:
    """A note may have line breaks and tabs; other control and format characters may not."""
    if any(unicodedata.category(c) in ("Cc", "Cf") and c not in "\n\r\t" for c in value):
        raise ValueError("control characters are not allowed")
    return value


Text40 = Annotated[str, Field(max_length=40), AfterValidator(_no_control_chars)]
Name = Annotated[Text200, AfterValidator(_coded("required", validate_name))]
CountryCode = Annotated[str, Field(pattern=COUNTRY_PATTERN)]
Note = Annotated[str, Field(max_length=2000), AfterValidator(_multiline)]
CreditLimit = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
PaymentTerms = Annotated[int, Field(ge=0, le=365)]
Accepted = Annotated[list[UUID], Field(max_length=50)]


def _blank_is_none(value: str | None) -> str | None:
    return (value.strip() or None) if value is not None else None


def _postal(country: str | None, value: str | None) -> str | None:
    """Checked against its country; a country with an error of its own is not checked twice."""
    value = _blank_is_none(value)
    if value is None or country is None:
        return value
    return _coded("postal_code", lambda v: validate_postal_code(country, v))(value)


# --- schemas: customers


class CustomerFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    business_id: Text40 | None = None
    vat_id: Text20 | None = None
    eori: Text20 | None = None
    # The country comes before the postal code, which is checked against it.
    country: CountryCode
    street: Text200 | None = None
    postal_code: Text20 | None = None
    city: Text100 | None = None
    # All empty = the visiting address (D122).
    billing_country: CountryCode | None = None
    billing_street: Text200 | None = None
    billing_postal_code: Text20 | None = None
    billing_city: Text100 | None = None
    # None = the company's default, 0 = due immediately.
    payment_terms_days: PaymentTerms | None = None
    # None = no limit. Only admins set it.
    credit_limit: CreditLimit | None = None
    note_internal: Note | None = None
    note_documents: Note | None = None
    default_delivery_time_type: TimeType | None = None
    po_required: bool = False
    customer_reference_required: bool = False
    pallet_exchange_agreed: bool = False
    is_occasional: bool = False
    default_department_id: UUID | None = None
    invoice_customer_id: UUID | None = None

    @field_validator(
        "business_id",
        "street",
        "city",
        "billing_street",
        "billing_city",
        "note_internal",
        "note_documents",
    )
    @classmethod
    def _blank(cls, value: str | None) -> str | None:
        return _blank_is_none(value)

    @field_validator("vat_id", "eori")
    @classmethod
    def _tax_ids(cls, value: str | None, info: ValidationInfo) -> str | None:
        value = _blank_is_none(value)
        if value is None:
            return None
        if info.field_name == "vat_id":
            return _coded("vat_id", validate_vat_id)(value)
        return _coded("eori", validate_eori)(value)

    @field_validator("postal_code")
    @classmethod
    def _postal_code(cls, value: str | None, info: ValidationInfo) -> str | None:
        return _postal(info.data.get("country"), value)

    @field_validator("billing_postal_code")
    @classmethod
    def _billing_postal_code(cls, value: str | None, info: ValidationInfo) -> str | None:
        # Without a billing country the address is in the customer's own country.
        return _postal(info.data.get("billing_country") or info.data.get("country"), value)

    @model_validator(mode="after")
    def _billing_address(self) -> Self:
        try:
            validate_billing_address(
                street=self.billing_street,
                postal_code=self.billing_postal_code,
                city=self.billing_city,
                country=self.billing_country,
            )
        except ValueError as error:
            raise PydanticCustomError(
                "billing_address", "the billing address is partial"
            ) from error
        return self


class CustomerCreate(CustomerFields):
    """A new customer, and with `create_site` its site at the visiting address."""

    create_site: bool = False
    # Empty = the customer's name and the city.
    site_name: Text200 | None = None
    # Empty = the country's time zone, when it has one.
    site_timezone: Text64 | None = None
    accepted_duplicates: Accepted = []

    @field_validator("site_name", "site_timezone")
    @classmethod
    def _site_blank(cls, value: str | None) -> str | None:
        return _blank_is_none(value)

    @field_validator("site_timezone")
    @classmethod
    def _site_zone(cls, value: str | None) -> str | None:
        return _coded("time_zone", validate_timezone)(value) if value is not None else None


class CustomerPatch(BaseModel):
    """Any subset of CustomerFields; send null to clear an optional field."""

    model_config = ConfigDict(extra="forbid")

    name: Text200 | None = None
    business_id: Text40 | None = None
    vat_id: Text20 | None = None
    eori: Text20 | None = None
    country: CountryCode | None = None
    street: Text200 | None = None
    postal_code: Text20 | None = None
    city: Text100 | None = None
    billing_country: CountryCode | None = None
    billing_street: Text200 | None = None
    billing_postal_code: Text20 | None = None
    billing_city: Text100 | None = None
    payment_terms_days: PaymentTerms | None = None
    credit_limit: CreditLimit | None = None
    note_internal: Note | None = None
    note_documents: Note | None = None
    default_delivery_time_type: TimeType | None = None
    po_required: bool | None = None
    customer_reference_required: bool | None = None
    pallet_exchange_agreed: bool | None = None
    is_occasional: bool | None = None
    default_department_id: UUID | None = None
    invoice_customer_id: UUID | None = None
    accepted_duplicates: Accepted = []


class LinkedRow(BaseModel):
    id: UUID
    name: str
    archived: bool


class CustomerDetail(CustomerFields):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    type: CustomerType
    # False for a viewer: `credit_limit` is then null whether or not there is a limit.
    credit_limit_visible: bool
    default_department: LinkedRow | None
    invoice_customer: LinkedRow | None
    archived_at: datetime | None


class CustomerItem(BaseModel):
    id: UUID
    name: str
    type: CustomerType
    city: str | None
    country: str
    business_id: str | None
    department_name: str | None
    invoice_customer_name: str | None
    is_occasional: bool
    archived_at: datetime | None


class CustomerPage(Page):
    items: list[CustomerItem]


# --- schemas: sites


class SiteFields(BaseModel):
    """A customer's own place. Its opening hours are not edited yet and stay as they are."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    name: Name
    # The country comes before the postal code, which is checked against it.
    country: CountryCode
    address: Text500 | None = None
    postal_code: Text20 | None = None
    # Required on every save; a row from before the rule may lack it.
    city: Annotated[Text100 | None, Field(validate_default=True)] = None
    timezone: Annotated[Text64, AfterValidator(_coded("time_zone", validate_timezone))]
    latitude: Annotated[Coordinate, Field(ge=-90, le=90)] | None = None
    longitude: Annotated[Coordinate, Field(ge=-180, le=180)] | None = None
    # None = not known (Plan Check: OPEN).
    has_loading_dock: bool | None = None
    tail_lift_required: bool | None = None
    forklift_available: bool | None = None
    side_loading_possible: bool = False
    max_vehicle_length_m: Length | None = None
    booking_required: bool = False
    requires_pickup_reference: bool = False
    requires_delivery_reference: bool = False
    note_internal: Note | None = None
    note_documents: Note | None = None

    @field_validator("address", "note_internal", "note_documents")
    @classmethod
    def _blank(cls, value: str | None) -> str | None:
        return _blank_is_none(value)

    @field_validator("city")
    @classmethod
    def _city(cls, value: str | None) -> str:
        value = _blank_is_none(value)
        if value is None:
            raise PydanticCustomError("required", "required")
        return value

    @field_validator("postal_code")
    @classmethod
    def _postal_code(cls, value: str | None, info: ValidationInfo) -> str | None:
        return _postal(info.data.get("country"), value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise PydanticCustomError(
                "coordinates_pair", "latitude and longitude are given together or not at all"
            )
        try:
            validate_site_features(
                LocationType.CUSTOMER_SITE,
                forklift_available=self.forklift_available,
                tail_lift_required=self.tail_lift_required,
                has_loading_dock=self.has_loading_dock,
            )
        except ValueError as error:
            raise PydanticCustomError(
                "dock_and_tail_lift", "a site with a loading dock does not need a tail lift"
            ) from error
        return self


class SiteCreate(SiteFields):
    accepted_duplicates: Accepted = []


class SitePatch(BaseModel):
    """Any subset of SiteFields; send null to clear an optional field."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID | None = None
    name: Text200 | None = None
    country: CountryCode | None = None
    address: Text500 | None = None
    postal_code: Text20 | None = None
    city: Text100 | None = None
    timezone: Text64 | None = None
    latitude: Annotated[Coordinate, Field(ge=-90, le=90)] | None = None
    longitude: Annotated[Coordinate, Field(ge=-180, le=180)] | None = None
    has_loading_dock: bool | None = None
    tail_lift_required: bool | None = None
    forklift_available: bool | None = None
    side_loading_possible: bool | None = None
    max_vehicle_length_m: Length | None = None
    booking_required: bool | None = None
    requires_pickup_reference: bool | None = None
    requires_delivery_reference: bool | None = None
    note_internal: Note | None = None
    note_documents: Note | None = None
    accepted_duplicates: Accepted = []


class SiteDetail(SiteFields):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    customer: LinkedRow
    archived_at: datetime | None


class SiteItem(BaseModel):
    id: UUID
    name: str
    customer_id: UUID
    customer_name: str
    address: str | None
    postal_code: str | None
    city: str | None
    country: str
    booking_required: bool
    has_coordinates: bool
    archived_at: datetime | None


class SitePage(Page):
    items: list[SiteItem]


class CustomerCreated(CustomerDetail):
    # The site made with `create_site`.
    site: SiteDetail | None


class TimeZoneSuggestion(BaseModel):
    # None = the country has several, or is not known: the user chooses.
    timezone: str | None


# --- schemas: duplicates


class DuplicateCode(StrEnum):
    # Exactly the same name: never saved.
    NAME_TAKEN = "name_taken"
    # Likely duplicates the user has not seen: saved when accepted.
    POSSIBLE_DUPLICATES = "possible_duplicates"


class DuplicateItem(BaseModel):
    id: UUID
    name: str
    # A site's customer; None for a customer and for a place of another kind.
    customer_name: str | None
    # False for a place that is no customer site (a terminal, a port): it is not opened here.
    editable: bool
    street: str | None
    postal_code: str | None
    city: str | None
    country: str
    archived: bool
    # Empty when the name is taken.
    reasons: list[DuplicateReason]


class DuplicateProblem(BaseModel):
    code: DuplicateCode
    customers: list[DuplicateItem]
    sites: list[DuplicateItem]


class DuplicateResponse(BaseModel):
    detail: DuplicateProblem | str


_DUPLICATE_ANSWER: dict[int | str, dict[str, Any]] = {409: {"model": DuplicateResponse}}


# --- helpers

_CUSTOMER_REQUIRED = {
    "name",
    "country",
    "po_required",
    "customer_reference_required",
    "pallet_exchange_agreed",
    "is_occasional",
}
_SITE_REQUIRED = {
    "customer_id",
    "name",
    "country",
    "timezone",
    "side_loading_possible",
    "booking_required",
    "requires_pickup_reference",
    "requires_delivery_reference",
}
_CUSTOMER_COLUMNS = tuple(f for f in CustomerFields.model_fields if f != "credit_limit")
_SITE_COLUMNS = tuple(SiteFields.model_fields)


def _refuse(code: str) -> NoReturn:
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, code)


def _missing(fields: Iterable[str]) -> NoReturn:
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        [{"type": "required", "loc": ["body", field], "msg": "required"} for field in fields],
    )


def _customer_values(row: Customer) -> dict[str, Any]:
    """The columns of the form and the archiving, as the change log keeps them."""
    return {
        **{name: getattr(row, name) for name in _CUSTOMER_COLUMNS},
        "credit_limit_cents": row.credit_limit_cents,
        "archived_at": row.archived_at,
    }


def _site_values(row: Location) -> dict[str, Any]:
    return {
        **{name: getattr(row, name) for name in _SITE_COLUMNS},
        "archived_at": row.archived_at,
    }


def _customer_changes(row: Customer, before: dict[str, Any]) -> list[AuditEntry]:
    return update_entries(AuditEntityType.CUSTOMER, row.id, before, _customer_values(row))


def _to_columns(fields: CustomerFields) -> dict[str, Any]:
    values = {name: getattr(fields, name) for name in _CUSTOMER_COLUMNS}
    time_type = fields.default_delivery_time_type
    values["default_delivery_time_type"] = time_type.value if time_type is not None else None
    values["credit_limit_cents"] = (
        decimal_to_cents(fields.credit_limit) if fields.credit_limit is not None else None
    )
    return values


def _credit_limit(row: Customer) -> Decimal | None:
    return cents_to_decimal(row.credit_limit_cents) if row.credit_limit_cents is not None else None


def _customer_or_404(session: Session, customer_id: UUID, *, lock: bool = False) -> Customer:
    row = session.get(Customer, customer_id, with_for_update=lock or None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "customer not found")
    return row


def _site_or_404(session: Session, site_id: UUID, *, lock: bool = False) -> Location:
    row = session.get(Location, site_id, with_for_update=lock or None)
    if row is None or row.type != LocationType.CUSTOMER_SITE.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "site not found")
    return row


def _is_admin(ctx: AuthContext) -> bool:
    return Role(ctx.user.role) is Role.ADMIN


def _ref(row: Customer | Department | None) -> LinkedRow | None:
    if row is None:
        return None
    return LinkedRow(id=row.id, name=row.name, archived=row.archived_at is not None)


def _customer_detail(session: Session, row: Customer, ctx: AuthContext) -> dict[str, Any]:
    visible = Role(ctx.user.role) in (Role.ADMIN, Role.PLANNER)
    department = row.default_department_id
    company = row.invoice_customer_id
    time_type = row.default_delivery_time_type
    return {
        **{name: getattr(row, name) for name in _CUSTOMER_COLUMNS},
        "credit_limit": _credit_limit(row) if visible else None,
        "credit_limit_visible": visible,
        "id": row.id,
        "type": CustomerType(row.type),
        "default_delivery_time_type": TimeType(time_type) if time_type is not None else None,
        "default_department": _ref(session.get(Department, department) if department else None),
        "invoice_customer": _ref(session.get(Customer, company) if company else None),
        "archived_at": _utc(row.archived_at),
    }


def _site_detail(session: Session, row: Location) -> SiteDetail:
    customer = _ref(session.get(Customer, row.customer_id))
    if customer is None:  # ck_locations_customer_site_has_customer
        raise RuntimeError(f"site {row.id} has no customer")
    return SiteDetail.model_construct(
        **{name: getattr(row, name) for name in _SITE_COLUMNS},
        id=row.id,
        customer=customer,
        archived_at=_utc(row.archived_at),
    )


def _check_customer_links(session: Session, row: Customer | None, fields: CustomerFields) -> None:
    """The department and the paying company must be active when they are set or changed; one
    archived since stays (D72)."""
    department_id = fields.default_department_id
    if department_id is not None and (row is None or row.default_department_id != department_id):
        department = session.get(Department, department_id)
        if department is None or department.archived_at is not None:
            _refuse("department_inactive")
    company_id = fields.invoice_customer_id
    if company_id is None or (row is not None and row.invoice_customer_id == company_id):
        return
    if row is not None:
        if row.id == company_id:
            _refuse("invoice_customer_self")
        if row.type == CustomerType.OWN_COMPANY.value:
            _refuse("invoice_customer_own_company")
    company = session.get(Customer, company_id)
    if company is None or company.archived_at is not None:
        _refuse("invoice_customer_inactive")
    if company.type == CustomerType.OWN_COMPANY.value:
        # The freight would be invoiced to ourselves; an internal order has its own payer (D54).
        _refuse("invoice_customer_is_own_company")


def _active_customer(session: Session, customer_id: UUID) -> Customer:
    """Locked for sharing, so the customer is not archived before the site is saved."""
    row = session.get(Customer, customer_id, with_for_update={"read": True})
    if row is None or row.archived_at is not None:
        _refuse("customer_inactive")
    return row


def _suggested_time_zone(session: Session, country: str) -> str | None:
    known = session.get(Country, country)
    return known.time_zone if known is not None else only_time_zone(country)


def _save(session: Session, ctx: AuthContext, entries: Iterable[AuditEntry]) -> None:
    write_audit(session, entries, changed_by=ctx.user.id, request_id=new_request_id())
    _commit(session)


# --- duplicates


def _customer_party(row: Customer | CustomerFields) -> Party:
    return Party(
        row.name,
        row.street,
        row.postal_code,
        row.city,
        row.country,
        row.business_id,
        row.vat_id,
    )


def _site_party(row: Location | SiteFields) -> Party:
    return Party(row.name, row.address, row.postal_code, row.city, row.country)


def _customer_duplicate(row: Customer, reasons: Iterable[DuplicateReason] = ()) -> DuplicateItem:
    return DuplicateItem(
        id=row.id,
        name=row.name,
        customer_name=None,
        editable=True,
        street=row.street,
        postal_code=row.postal_code,
        city=row.city,
        country=row.country,
        archived=row.archived_at is not None,
        reasons=list(reasons),
    )


def _site_duplicate(
    session: Session, row: Location, reasons: Iterable[DuplicateReason] = ()
) -> DuplicateItem:
    customer = session.get(Customer, row.customer_id) if row.customer_id else None
    return DuplicateItem(
        id=row.id,
        name=row.name,
        customer_name=customer.name if customer is not None else None,
        editable=row.type == LocationType.CUSTOMER_SITE.value,
        street=row.address,
        postal_code=row.postal_code,
        city=row.city,
        country=row.country,
        archived=row.archived_at is not None,
        reasons=list(reasons),
    )


def _conflict(
    code: DuplicateCode, customers: list[DuplicateItem], sites: list[DuplicateItem]
) -> NoReturn:
    problem = DuplicateProblem(code=code, customers=customers, sites=sites)
    raise HTTPException(status.HTTP_409_CONFLICT, problem.model_dump(mode="json"))


def _check_names(
    session: Session,
    *,
    customer: str | None = None,
    site: str | None = None,
    own_id: UUID | None = None,
) -> None:
    """Exactly the same name, archived rows and places of every kind included."""
    customers = session.scalars(select(Customer).where(Customer.name == customer))
    sites = session.scalars(select(Location).where(Location.name == site))
    taken_customers = [_customer_duplicate(row) for row in customers if row.id != own_id]
    taken_sites = [_site_duplicate(session, row) for row in sites if row.id != own_id]
    if taken_customers or taken_sites:
        _conflict(DuplicateCode.NAME_TAKEN, taken_customers, taken_sites)


def _check_duplicates(
    session: Session,
    accepted: list[UUID],
    *,
    customer: CustomerFields | None = None,
    site: SiteFields | None = None,
    own_id: UUID | None = None,
) -> None:
    """Refuse once with the likely duplicates; the ones the user accepted pass. `own_id` is the
    row being edited."""
    customers = {}
    sites = {}
    customer_matches = []
    site_matches = []
    if customer is not None:
        customers = {row.id: row for row in session.scalars(select(Customer)) if row.id != own_id}
        customer_matches = find_duplicates(
            _customer_party(customer), ((i, _customer_party(r)) for i, r in customers.items())
        )
    if site is not None:
        query = select(Location).where(Location.type == LocationType.CUSTOMER_SITE.value)
        sites = {row.id: row for row in session.scalars(query) if row.id != own_id}
        site_matches = find_duplicates(
            _site_party(site), ((i, _site_party(r)) for i, r in sites.items()), sites=True
        )
    if unseen([*customer_matches, *site_matches], accepted):
        _conflict(
            DuplicateCode.POSSIBLE_DUPLICATES,
            [_customer_duplicate(customers[m.id], m.reasons) for m in customer_matches],
            [_site_duplicate(session, sites[m.id], m.reasons) for m in site_matches],
        )


# --- customers


@router.get("/customers", response_model=CustomerPage)
def list_customers(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> CustomerPage:
    """Customers and the own company by name; the search reads the name, city, postal code and
    business ID."""
    company = aliased(Customer)
    query: Any = (
        select(Customer, Department.name.label("department"), company.name.label("company"))
        .outerjoin(Department, Department.id == Customer.default_department_id)
        .outerjoin(company, company.id == Customer.invoice_customer_id)
    )
    if not include_archived:
        query = query.where(Customer.archived_at.is_(None))
    pattern = like_pattern(search)
    if pattern is not None:
        columns = (Customer.name, Customer.city, Customer.postal_code, Customer.business_id)
        query = query.where(or_(*(c.ilike(pattern, escape=LIKE_ESCAPE) for c in columns)))
    total = _count(session, query)
    rows = session.execute(
        query.order_by(func.lower(Customer.name), Customer.id).limit(limit).offset(offset)
    ).all()
    return CustomerPage(
        items=[
            CustomerItem(
                id=row.id,
                name=row.name,
                type=CustomerType(row.type),
                city=row.city,
                country=row.country,
                business_id=row.business_id,
                department_name=department,
                invoice_customer_name=company_name,
                is_occasional=row.is_occasional,
                archived_at=_utc(row.archived_at),
            )
            for row, department, company_name in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/customers/{customer_id}", response_model=CustomerDetail)
def get_customer(customer_id: UUID, ctx: ReaderDep, session: SessionDep) -> CustomerDetail:
    return CustomerDetail.model_construct(
        **_customer_detail(session, _customer_or_404(session, customer_id), ctx)
    )


def _new_site(session: Session, body: CustomerCreate, customer_id: UUID) -> SiteFields:
    """The site at the visiting address of a new customer."""
    missing = ["city"] if body.city is None else []
    timezone = body.site_timezone or _suggested_time_zone(session, body.country)
    if timezone is None:
        missing.append("site_timezone")
    if missing:
        _missing(missing)
    name = body.site_name or f"{body.name}, {body.city}"
    if len(name) > 200:
        _missing(["site_name"])
    return SiteFields(
        customer_id=customer_id,
        name=name,
        country=body.country,
        address=body.street,
        postal_code=body.postal_code,
        city=body.city,
        timezone=timezone or "",
    )


@router.post(
    "/customers",
    response_model=CustomerCreated,
    status_code=status.HTTP_201_CREATED,
    responses=_DUPLICATE_ANSWER,
)
def create_customer(body: CustomerCreate, ctx: EditorDep, session: SessionDep) -> CustomerCreated:
    """Add a customer, and with `create_site` its site in the same save."""
    if body.credit_limit is not None and not _is_admin(ctx):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "credit_limit_admin_only")
    _check_customer_links(session, None, body)
    values = _to_columns(body)
    row = Customer(id=uuid.uuid4(), type=CustomerType.CUSTOMER.value, **values)
    site = _new_site(session, body, row.id) if body.create_site else None
    _check_names(session, customer=body.name, site=site.name if site is not None else None)
    _check_duplicates(session, body.accepted_duplicates, customer=body, site=site)

    session.add(row)
    _commit(session, flush_only=True)
    entries = [create_entry(AuditEntityType.CUSTOMER, row.id, _customer_values(row))]
    place = None
    if site is not None:
        place = _add_site(session, site)
        entries.append(create_entry(AuditEntityType.LOCATION, place.id, _site_values(place)))
    _save(session, ctx, entries)
    return CustomerCreated.model_construct(
        **_customer_detail(session, row, ctx),
        site=_site_detail(session, place) if place is not None else None,
    )


@router.patch(
    "/customers/{customer_id}", response_model=CustomerDetail, responses=_DUPLICATE_ANSWER
)
def update_customer(
    customer_id: UUID, body: CustomerPatch, ctx: EditorDep, session: SessionDep
) -> CustomerDetail:
    row = _customer_or_404(session, customer_id, lock=True)
    _not_archived(row.archived_at)
    if row.type == CustomerType.OWN_COMPANY.value and not _is_admin(ctx):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "own_company_admin_only")
    current = {
        **{name: getattr(row, name) for name in _CUSTOMER_COLUMNS},
        "credit_limit": _credit_limit(row),
    }
    merged = _merge(current, body, _CUSTOMER_REQUIRED)
    merged.pop("accepted_duplicates", None)
    fields = _validated(CustomerFields, merged)
    if fields.credit_limit != current["credit_limit"] and not _is_admin(ctx):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "credit_limit_admin_only")
    _check_customer_links(session, row, fields)
    if fields.name != row.name:
        _check_names(session, customer=fields.name, own_id=row.id)
    if _customer_party(fields) != _customer_party(row):
        _check_duplicates(session, body.accepted_duplicates, customer=fields, own_id=row.id)
    before = _customer_values(row)
    for column, value in _to_columns(fields).items():
        setattr(row, column, value)
    _commit(session, flush_only=True)
    _save(
        session,
        ctx,
        update_entries(AuditEntityType.CUSTOMER, row.id, before, _customer_values(row)),
    )
    return CustomerDetail.model_construct(**_customer_detail(session, row, ctx))


def _set_customer_archived(
    session: Session, ctx: AuthContext, customer_id: UUID, archived: bool
) -> ArchiveState:
    row = _customer_or_404(session, customer_id, lock=True)
    if archived and row.type == CustomerType.OWN_COMPANY.value:
        # Internal orders and the own carrier rest on it (D54, D73).
        raise HTTPException(status.HTTP_409_CONFLICT, "own_company")
    before = _customer_values(row)
    row.archived_at = archive(row.archived_at, datetime.now(UTC)) if archived else None
    _save(
        session,
        ctx,
        update_entries(AuditEntityType.CUSTOMER, row.id, before, _customer_values(row)),
    )
    return ArchiveState(id=row.id, archived_at=_utc(row.archived_at))


@router.post("/customers/{customer_id}/archive", response_model=ArchiveState)
def archive_customer(customer_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    """The customer's sites stay in use: goods may still go there. They are archived one by one."""
    return _set_customer_archived(session, ctx, customer_id, archived=True)


@router.post("/customers/{customer_id}/unarchive", response_model=ArchiveState)
def unarchive_customer(customer_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    return _set_customer_archived(session, ctx, customer_id, archived=False)


# --- sites


def _add_site(session: Session, fields: SiteFields) -> Location:
    values = {name: getattr(fields, name) for name in _SITE_COLUMNS}
    row = Location(id=uuid.uuid4(), type=LocationType.CUSTOMER_SITE.value, **values)
    session.add(row)
    _commit(session, flush_only=True)
    return row


@router.get("/customer-sites", response_model=SitePage)
def list_sites(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    customer_id: Annotated[UUID | None, Query()] = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> SitePage:
    """The customers' sites by name; the search reads the name, the customer, city and postal
    code."""
    query: Any = (
        select(Location, Customer.name)
        .join(Customer, Customer.id == Location.customer_id)
        .where(Location.type == LocationType.CUSTOMER_SITE.value)
    )
    if not include_archived:
        query = query.where(Location.archived_at.is_(None))
    if customer_id is not None:
        query = query.where(Location.customer_id == customer_id)
    pattern = like_pattern(search)
    if pattern is not None:
        columns = (Location.name, Customer.name, Location.city, Location.postal_code)
        query = query.where(or_(*(c.ilike(pattern, escape=LIKE_ESCAPE) for c in columns)))
    total = _count(session, query)
    rows = session.execute(
        query.order_by(func.lower(Location.name), Location.id).limit(limit).offset(offset)
    ).all()
    return SitePage(
        items=[
            SiteItem(
                id=row.id,
                name=row.name,
                customer_id=row.customer_id,
                customer_name=customer_name,
                address=row.address,
                postal_code=row.postal_code,
                city=row.city,
                country=row.country,
                booking_required=row.booking_required,
                has_coordinates=row.latitude is not None,
                archived_at=_utc(row.archived_at),
            )
            for row, customer_name in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/customer-sites/{site_id}", response_model=SiteDetail)
def get_site(site_id: UUID, _: ReaderDep, session: SessionDep) -> SiteDetail:
    return _site_detail(session, _site_or_404(session, site_id))


@router.post(
    "/customer-sites",
    response_model=SiteDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_DUPLICATE_ANSWER,
)
def create_site(body: SiteCreate, ctx: EditorDep, session: SessionDep) -> SiteDetail:
    _active_customer(session, body.customer_id)
    _check_names(session, site=body.name)
    _check_duplicates(session, body.accepted_duplicates, site=body)
    row = _add_site(session, body)
    _save(session, ctx, [create_entry(AuditEntityType.LOCATION, row.id, _site_values(row))])
    return _site_detail(session, row)


@router.patch("/customer-sites/{site_id}", response_model=SiteDetail, responses=_DUPLICATE_ANSWER)
def update_site(site_id: UUID, body: SitePatch, ctx: EditorDep, session: SessionDep) -> SiteDetail:
    row = _site_or_404(session, site_id, lock=True)
    _not_archived(row.archived_at)
    current = {name: getattr(row, name) for name in _SITE_COLUMNS}
    merged = _merge(current, body, _SITE_REQUIRED)
    merged.pop("accepted_duplicates", None)
    fields = _validated(SiteFields, merged)
    if fields.customer_id != row.customer_id:
        _active_customer(session, fields.customer_id)
    if fields.name != row.name:
        _check_names(session, site=fields.name, own_id=row.id)
    if _site_party(fields) != _site_party(row):
        _check_duplicates(session, body.accepted_duplicates, site=fields, own_id=row.id)
    before = _site_values(row)
    for column in _SITE_COLUMNS:
        setattr(row, column, getattr(fields, column))
    _commit(session, flush_only=True)
    _save(session, ctx, update_entries(AuditEntityType.LOCATION, row.id, before, _site_values(row)))
    return _site_detail(session, row)


def _set_site_archived(
    session: Session, ctx: AuthContext, site_id: UUID, archived: bool
) -> ArchiveState:
    row = _site_or_404(session, site_id, lock=True)
    before = _site_values(row)
    if archived:
        row.archived_at = archive(row.archived_at, datetime.now(UTC))
    else:
        customer = session.get(Customer, row.customer_id, with_for_update={"read": True})
        if customer is not None and customer.archived_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "customer_archived")
        row.archived_at = None
    _save(session, ctx, update_entries(AuditEntityType.LOCATION, row.id, before, _site_values(row)))
    return ArchiveState(id=row.id, archived_at=_utc(row.archived_at))


@router.post("/customer-sites/{site_id}/archive", response_model=ArchiveState)
def archive_site(site_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    return _set_site_archived(session, ctx, site_id, archived=True)


@router.post("/customer-sites/{site_id}/unarchive", response_model=ArchiveState)
def unarchive_site(site_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    return _set_site_archived(session, ctx, site_id, archived=False)


@router.get("/lookups/time-zone", response_model=TimeZoneSuggestion)
def suggest_time_zone(
    _: ReaderDep, session: SessionDep, country: Annotated[str, Query(pattern=COUNTRY_PATTERN)]
) -> TimeZoneSuggestion:
    """The time zone a place in the country most likely has."""
    return TimeZoneSuggestion(timezone=_suggested_time_zone(session, country))
