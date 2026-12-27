"""Request and response bodies of the order API (2C-1b, D130, D131, D138).

Inputs are typed and bounded so that no value can break a column type; the rules (required
values, contradictions, warnings) are not repeated here: they are the domain's findings, which
the responses carry (`order_validation`). Money (the declared value) is decimal in the API and
cents in the database, converted only in `domain.money` (D28). Decimals leave the API as strings.
"""

import unicodedata
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from domain.departments import DepartmentSource
from domain.directions import OrderDirection
from domain.holds import HoldCategory, HoldOrigin, HoldType
from domain.load_metrics import LoadMetrics
from domain.locations import LocationType
from domain.order_states import OrderStatus
from domain.order_validation import Severity
from domain.orders import (
    FreightTerms,
    GoodsCategory,
    HighValueCategory,
    Incoterm,
    InstructionVisibility,
    LoadType,
    OrderSource,
    OrderType,
    PalletType,
    PayerSource,
)
from domain.parties import ContactRole, CustomerType
from domain.payer import PayerBasis, PayerSide
from domain.time_types import TimeType

MAX_LINES = 200
MAX_DANGEROUS_GOODS = 50
# A few warnings per line at most.
MAX_SHOWN_WARNINGS = 1000


def _single_line(value: str) -> str:
    """No control or format characters (NUL, separators, invisible or bidirectional marks)."""
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in value):
        raise ValueError("control characters are not allowed")
    return value


def _multi_line(value: str) -> str:
    """Like `_single_line`, but a note or an instruction may have line breaks and tabs."""
    if any(
        unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") and c not in "\n\r\t" for c in value
    ):
        raise ValueError("control characters are not allowed")
    return value


def _trimmed(value: object) -> object:
    """An identifier is compared and searched as typed between its ends: leading and trailing
    whitespace (a pasted tab or line break included) is dropped before the other checks. A value
    of whitespace only stays empty and is refused as `text_blank`, never quietly cleared."""
    return value.strip() if isinstance(value, str) else value


def _no_zone(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("a local time has no time zone")
    return value


_Line = AfterValidator(_single_line)
Text2 = Annotated[str, Field(max_length=2), _Line]
Text3 = Annotated[str, Field(max_length=3), _Line]
Text4 = Annotated[str, Field(max_length=4), _Line]
Text20 = Annotated[str, Field(max_length=20), _Line]
Text30 = Annotated[str, Field(max_length=30), _Line]
Text50 = Annotated[str, Field(max_length=50), _Line]
Text100 = Annotated[str, Field(max_length=100), _Line]
# The references and the PO number (D138).
Reference = Annotated[str, Field(max_length=100), _Line, BeforeValidator(_trimmed)]
Text300 = Annotated[str, Field(max_length=300), _Line]
Note = Annotated[str, Field(max_length=4000), AfterValidator(_multi_line)]
Count = Annotated[int, Field(ge=-1_000_000, le=1_000_000)]
Centimetres = Annotated[int, Field(ge=-100_000, le=100_000)]
# An internal height of a load unit, as `load_units.internal_height_m` (Numeric(4, 2)).
# Not positive is the server's finding `min_internal_height_not_positive`, shown at the field.
Metres = Annotated[Decimal, Field(max_digits=4, decimal_places=2)]
# A window's day and clock time at the place (D80): no time zone, and a day that every zone has.
LocalDate = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]
LocalTime = Annotated[time, AfterValidator(_no_zone)]
Celsius = Annotated[Decimal, Field(ge=Decimal("-99.9"), le=Decimal("99.9"), decimal_places=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- input ------------------------------------------------------------------------------------


class WindowIn(Strict):
    """Earliest and Latest (D80): a date and an optional local clock time each."""

    earliest_date: LocalDate | None = None
    earliest_time: LocalTime | None = None
    latest_date: LocalDate | None = None
    latest_time: LocalTime | None = None


class DeclaredValue(Strict):
    amount: Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
    currency: Text3


class OrderLineIn(Strict):
    # An existing line of this order; omitted for a new line.
    id: UUID | None = None
    description: Note | None = None
    package_type: Text30 | None = None
    quantity: Count | None = None
    inner_quantity: Count | None = None
    inner_package_type: Text30 | None = None
    pallet_type: PalletType | None = None
    length_cm: Centimetres | None = None
    width_cm: Centimetres | None = None
    height_cm: Centimetres | None = None
    weight_kg: Annotated[Decimal, Field(max_digits=10, decimal_places=2)] | None = None
    volume_m3: Annotated[Decimal, Field(max_digits=8, decimal_places=3)] | None = None
    declared_ldm: Annotated[Decimal, Field(max_digits=5, decimal_places=2)] | None = None
    declared_pallet_places: Count | None = None
    stackable: bool = False
    marks: Note | None = None
    odour_emitting: bool = False
    odour_sensitive: bool = False


class DangerousGoodIn(Strict):
    id: UUID | None = None
    # The line it belongs to: its position in `lines` of the same request (none = the order).
    line_index: Annotated[int, Field(ge=0, lt=MAX_LINES)] | None = None
    un_number: Text4 | None = None
    proper_shipping_name: Text300 | None = None
    hazard_class: Text3 | None = None
    subsidiary_hazards: Annotated[list[Text3], Field(max_length=5)] = []
    packing_group: Text3 | None = None
    package_count: Count | None = None
    package_type: Text50 | None = None
    quantity: Annotated[Decimal, Field(max_digits=12, decimal_places=3)] | None = None
    quantity_unit: Text2 | None = None
    transport_category: Annotated[int, Field(ge=0, le=9)] | None = None
    tunnel_code: Text20 | None = None
    environmentally_hazardous: bool = False
    limited_quantity: bool = False
    excepted_quantity: bool = False


class TemperatureIn(Strict):
    temp_setpoint_c: Celsius | None = None
    temp_min_c: Celsius | None = None
    temp_max_c: Celsius | None = None
    temp_tolerance_min: Annotated[int, Field(ge=-100_000, le=100_000)] | None = None
    precool_required: bool = False
    gdp: bool = False


class OrderIn(Strict):
    """A whole order. A draft needs only the orderer (`customer_id`, D131)."""

    order_type: OrderType = OrderType.GOODS
    load_type: LoadType | None = None
    customer_id: UUID
    contact_id: UUID | None = None
    # Unless `payer_source` is `manual`, the server suggests the payer (Incoterm or order, D140).
    payer_customer_id: UUID | None = None
    # A suggested payer is stored with the suggestion's rule whatever is sent here; only
    # `manual` is the user's choice (D140).
    payer_source: PayerSource = PayerSource.ORDER_RULE
    # D141: the server suggests the department (the orderer's default, else the user's own)
    # unless it is chosen: `department_source` `manual`, or a department without a source.
    # A confirmed order's department changes only with `POST /orders/{id}/move-department`.
    department_id: UUID | None = None
    department_source: DepartmentSource | None = None
    shipper_customer_id: UUID | None = None
    consignee_customer_id: UUID | None = None
    pickup_location_id: UUID | None = None
    delivery_location_id: UUID | None = None
    pickup: WindowIn = WindowIn()
    delivery: WindowIn = WindowIn()
    # Omitted on create: the customer's default (D80).
    delivery_time_type: TimeType | None = None
    customer_reference: Reference | None = None
    po_number: Reference | None = None
    pickup_reference: Reference | None = None
    delivery_reference: Reference | None = None
    # D140: the delivery term (e.g. DAP Hamburg); the freight terms are derived, not sent.
    incoterm_code: Incoterm | None = None
    incoterm_place: Reference | None = None
    incoterm_version: Literal["2020"] = "2020"
    goods_category: GoodsCategory | None = None
    high_value_category: HighValueCategory | None = None
    # I110: at the pickup, at the delivery or at both.
    pickup_tail_lift: bool = False
    delivery_tail_lift: bool = False
    xl_certified: bool = False
    coil_well: bool = False
    tir_cable: bool = False
    top_loading: bool = False
    # D139: metres; the form's Mega choice fills in 3.00.
    min_internal_height_m: Metres | None = None
    customs_required: bool = False
    declared_value: DeclaredValue | None = None
    note_internal: Note | None = None
    note_carrier: Note | None = None
    note_freight_exchange: Note | None = None
    pickup_instruction: Note | None = None
    pickup_instruction_visibility: InstructionVisibility = InstructionVisibility.PRINT
    delivery_instruction: Note | None = None
    delivery_instruction_visibility: InstructionVisibility = InstructionVisibility.PRINT
    # I110: the place wants to be told before the delivery arrives.
    delivery_notice_required: bool = False
    lines: Annotated[list[OrderLineIn], Field(max_length=MAX_LINES)] = []
    dangerous_goods: Annotated[list[DangerousGoodIn], Field(max_length=MAX_DANGEROUS_GOODS)] = []
    temperature: TemperatureIn | None = None


class OrderUpdate(OrderIn):
    # An instruction visibility left out keeps the stored one (the default is a new order's).
    # `updated_at` of the order as the client read it; another value means 409 `stale`.
    expected_updated_at: datetime


class LineChoice(Strict):
    pallet_type: PalletType | None = None


class DangerousGoodsChoice(Strict):
    limited_quantity: bool = False
    excepted_quantity: bool = False


class RequiredFieldsRequest(Strict):
    """The values of the form that decide which other fields the confirmation requires."""

    order_type: OrderType = OrderType.GOODS
    load_type: LoadType | None = None
    customer_id: UUID | None = None
    payer_customer_id: UUID | None = None
    payer_source: PayerSource = PayerSource.ORDER_RULE
    shipper_customer_id: UUID | None = None
    consignee_customer_id: UUID | None = None
    incoterm_code: Incoterm | None = None
    delivery_time_type: TimeType | None = None
    lines: Annotated[list[LineChoice], Field(max_length=MAX_LINES)] = []
    dangerous_goods: Annotated[
        list[DangerousGoodsChoice], Field(max_length=MAX_DANGEROUS_GOODS)
    ] = []


class RequiredFields(BaseModel):
    """Paths as in the findings, e.g. `lines[0].weight_kg`; `lines[0].size` is met by the
    dimensions, the LDM or the volume."""

    fields: list[str]


class ShownWarning(Strict):
    """A warning as the API gave it. Only compared, never stored."""

    code: Annotated[str, Field(max_length=100)]
    path: Annotated[str, Field(max_length=200)] | None = None
    detail: Annotated[str, Field(max_length=1000)] | None = None


class ConfirmRequest(Strict):
    expected_updated_at: datetime
    # The warnings the user saw before confirming (D138). Any other warning refuses the
    # confirmation, so it is never passed unseen. Left out: the warnings are not compared.
    shown_warnings: Annotated[list[ShownWarning], Field(max_length=MAX_SHOWN_WARNINGS)] | None = (
        None
    )


class CopyWindow(Strict):
    """One day of a copy (D138): it becomes both Earliest and Latest."""

    date: LocalDate | None = None
    earliest_time: LocalTime | None = None
    latest_time: LocalTime | None = None

    @model_validator(mode="after")
    def _times_have_a_day(self) -> Self:
        if self.date is None and (self.earliest_time or self.latest_time) is not None:
            raise ValueError("a clock time needs a date")
        return self


class CopyRequest(Strict):
    """What the copy is asked for (D138); everything may be left out."""

    pickup: CopyWindow = CopyWindow()
    delivery: CopyWindow = CopyWindow()
    customer_reference: Reference | None = None


class CancelRequest(Strict):
    expected_updated_at: datetime
    reason: Note


class MoveDepartmentRequest(Strict):
    """Siirrä osastolle (D141): the reason is required when the order already has a department."""

    expected_updated_at: datetime
    department_id: UUID
    reason: Note | None = None


# --- output -----------------------------------------------------------------------------------


class Finding(BaseModel):
    """A domain finding (`order_validation`); the UI translates the code (D34)."""

    code: str
    severity: Severity
    path: str | None
    detail: str | None


class Metrics(BaseModel):
    quantity: int | None
    actual_weight_kg: Decimal | None
    ldm: Decimal | None
    volume_m3: Decimal | None
    pallet_places: int | None
    chargeable_weight_kg: Decimal | None
    lines_without_weight: int
    lines_without_ldm: int
    # The load type the lines fit (D40); a warning shows when it exceeds the chosen one.
    suggested_load_type: LoadType | None

    @classmethod
    def of(cls, metrics: LoadMetrics, quantity: int | None, suggested: LoadType | None) -> Self:
        return cls(
            quantity=quantity,
            actual_weight_kg=metrics.actual_weight_kg,
            ldm=metrics.ldm,
            volume_m3=metrics.volume_m3,
            pallet_places=metrics.pallet_places,
            chargeable_weight_kg=metrics.chargeable_weight_kg,
            lines_without_weight=metrics.lines_without_weight,
            lines_without_ldm=metrics.lines_without_ldm,
            suggested_load_type=suggested,
        )


class OrderLineOut(BaseModel):
    id: UUID
    line_no: int
    description: str | None
    package_type: str | None
    quantity: int | None
    inner_quantity: int | None
    inner_package_type: str | None
    pallet_type: PalletType | None
    length_cm: int | None
    width_cm: int | None
    height_cm: int | None
    weight_kg: Decimal | None
    volume_m3: Decimal | None
    declared_ldm: Decimal | None
    declared_pallet_places: int | None
    stackable: bool
    marks: str | None
    odour_emitting: bool
    odour_sensitive: bool
    # Computed (D40, D135, D136), not stored.
    ldm: Decimal | None
    pallet_places: int | None
    computed_volume_m3: Decimal | None


class DangerousGoodOut(BaseModel):
    id: UUID
    line_index: int | None
    un_number: str | None
    proper_shipping_name: str | None
    hazard_class: str | None
    subsidiary_hazards: list[str]
    packing_group: str | None
    package_count: int | None
    package_type: str | None
    quantity: Decimal | None
    quantity_unit: str | None
    transport_category: int | None
    tunnel_code: str | None
    environmentally_hazardous: bool
    limited_quantity: bool
    excepted_quantity: bool


class TemperatureOut(BaseModel):
    temp_setpoint_c: Decimal | None
    temp_min_c: Decimal | None
    temp_max_c: Decimal | None
    temp_tolerance_min: int | None
    precool_required: bool
    gdp: bool


class WindowOut(BaseModel):
    earliest_date: date | None
    earliest_time: time | None
    latest_date: date | None
    latest_time: time | None


class HoldOut(BaseModel):
    id: UUID
    hold_type: HoldType
    category: HoldCategory
    reason: str
    origin: HoldOrigin


class PayerNoteOut(BaseModel):
    warning: str
    detail: str | None


class PayerSuggestionOut(BaseModel):
    """The suggested payer (D140); `customer_id` is null when the dispatcher must choose."""

    customer_id: UUID | None
    customer_name: str | None
    # D142: the party the suggested company pays for; null = the payer pays for itself.
    party_id: UUID | None
    party_name: str | None
    basis: PayerBasis | None
    source: PayerSource
    incoterm: Incoterm | None
    # Who pays the main carriage under the Incoterm, e.g. DAP -> seller.
    side: PayerSide | None
    notes: list[PayerNoteOut]


class Actions(BaseModel):
    """What the state allows (`order_states`), so the UI needs no copy of the state machine."""

    can_edit: bool
    # Fields a delivered order still lets change; null = every field (or none, when not editable).
    editable_fields: list[str] | None
    can_confirm: bool
    can_cancel: bool
    can_delete: bool
    can_copy: bool
    # D141: a confirmed order's department is not edited but moved (`move-department`).
    can_move_department: bool
    move_reason_required: bool


class OrderRef(BaseModel):
    id: UUID
    order_code: str | None


class NamedRef(BaseModel):
    """A customer, contact or department the order points to, for display. An archived row keeps
    its name (D72): an old order never shows a blank."""

    id: UUID
    name: str
    archived: bool


class CustomerRef(NamedRef):
    """A customer party with the flags the form shows as hints (D130, D138): the payer's flags
    decide whether a PO or the customer's reference is required."""

    po_required: bool
    customer_reference_required: bool
    # The own company: an order it places is internal (D54), with no freight terms (D140). The
    # form predicts the terms from this, as the server tells an internal order apart.
    own_company: bool


class PlaceRef(NamedRef):
    city: str | None
    country: str
    # The location's IANA time zone: the order's windows are local times there.
    timezone: str
    # Hints for the form (D120, D138); the confirmation's findings stay the server's.
    booking_required: bool
    requires_pickup_reference: bool
    requires_delivery_reference: bool


class OrderNames(BaseModel):
    """Display names for the ids in OrderDetail (customer, contact, parties, places), with the
    customers' and places' flags; archived rows included (D72)."""

    customer: CustomerRef
    contact: NamedRef | None
    payer: CustomerRef | None
    # D142: the party the payer pays for.
    payer_party: CustomerRef | None
    department: NamedRef | None
    shipper: CustomerRef | None
    consignee: CustomerRef | None
    pickup_location: PlaceRef | None
    delivery_location: PlaceRef | None


class OrderDetail(BaseModel):
    id: UUID
    order_code: str | None
    status: OrderStatus
    source: OrderSource
    order_type: OrderType
    load_type: LoadType | None
    customer_id: UUID
    contact_id: UUID | None
    payer_customer_id: UUID | None
    payer_source: PayerSource
    payer_party_customer_id: UUID | None
    department_id: UUID | None
    department_source: DepartmentSource | None
    shipper_customer_id: UUID | None
    consignee_customer_id: UUID | None
    pickup_location_id: UUID | None
    delivery_location_id: UUID | None
    pickup: WindowOut
    delivery: WindowOut
    delivery_time_type: TimeType | None
    customer_reference: str | None
    po_number: str | None
    pickup_reference: str | None
    delivery_reference: str | None
    incoterm_code: Incoterm | None
    incoterm_place: str | None
    incoterm_version: str
    # Derived from the payer, or the party it pays for (D140, D142), never stored.
    freight_terms: FreightTerms | None
    goods_category: GoodsCategory | None
    high_value_category: HighValueCategory | None
    pickup_tail_lift: bool
    delivery_tail_lift: bool
    xl_certified: bool
    coil_well: bool
    tir_cable: bool
    top_loading: bool
    min_internal_height_m: Decimal | None
    customs_required: bool
    declared_value: DeclaredValue | None
    note_internal: str | None
    note_carrier: str | None
    note_freight_exchange: str | None
    pickup_instruction: str | None
    pickup_instruction_visibility: InstructionVisibility
    delivery_instruction: str | None
    delivery_instruction_visibility: InstructionVisibility
    delivery_notice_required: bool
    quote_valid_until: date | None
    caused_by_order_id: UUID | None
    copied_from: OrderRef | None
    split_from_order_id: UUID | None
    confirmed_at: datetime | None
    confirmed_by: UUID | None
    cancel_reason: str | None
    reject_reason: str | None
    created_by: UUID | None
    created_at: datetime
    updated_by: UUID | None
    # The version to send back as `expected_updated_at`.
    updated_at: datetime
    lines: list[OrderLineOut]
    dangerous_goods: list[DangerousGoodOut]
    temperature: TemperatureOut | None
    names: OrderNames
    metrics: Metrics
    findings: list[Finding]
    holds: list[HoldOut]
    payer_suggestion: PayerSuggestionOut | None
    actions: Actions


class PlaceSummary(BaseModel):
    location_id: UUID | None
    name: str | None
    city: str | None
    country: str | None


class SearchHit(BaseModel):
    """What a search found in an order, when the list row does not show it (D138): the order's
    field, and its text (a party's name)."""

    field: Literal[
        "customer_reference",
        "po_number",
        "pickup_reference",
        "delivery_reference",
        "shipper_customer_id",
        "consignee_customer_id",
    ]
    value: str


class OrderListItem(BaseModel):
    id: UUID
    order_code: str | None
    status: OrderStatus
    order_type: OrderType
    load_type: LoadType | None
    customer_id: UUID
    customer_name: str
    # D141: the department (archived ones keep their name) and the derived direction.
    department: NamedRef | None
    direction: OrderDirection | None
    customer_reference: str | None
    po_number: str | None
    pickup_reference: str | None
    delivery_reference: str | None
    pickup: PlaceSummary
    pickup_window: WindowOut
    delivery: PlaceSummary
    delivery_window: WindowOut
    delivery_time_type: TimeType | None
    quantity: int | None
    weight_kg: Decimal | None
    ldm: Decimal | None
    chargeable_weight_kg: Decimal | None
    has_dangerous_goods: bool
    has_temperature: bool
    has_active_hold: bool
    updated_at: datetime
    # Only in a search: the best match, when the code and the orderer's name do not match.
    match: SearchHit | None


class OrderPage(BaseModel):
    items: list[OrderListItem]
    total: int
    limit: int
    offset: int


class HistoryEntry(BaseModel):
    entity_type: str
    entity_id: UUID
    action: str
    # Set for an update: the changed field. A create or delete carries the whole row as JSON.
    field: str | None
    old_value: Any
    new_value: Any
    # Why, for a change that needs a reason (D141).
    reason: str | None


class HistoryGroup(BaseModel):
    """One save: every change it made, with who made it and when (D129)."""

    request_id: UUID
    changed_at: datetime
    changed_by: UUID | None
    # The user's sign-in address; null = the system, or hidden (`changed_by_visible`).
    changed_by_email: str | None
    # False for a viewer when a user made the change (D150).
    changed_by_visible: bool
    entries: list[HistoryEntry]


class HistoryPage(BaseModel):
    items: list[HistoryGroup]
    # Names of the departments, customers and contacts the page's changes mention, by id (D141,
    # D142), archived ones included.
    names: dict[str, str]
    total: int
    limit: int
    offset: int


class CustomerLookup(BaseModel):
    id: UUID
    name: str
    type: CustomerType
    country: str
    city: str | None
    is_occasional: bool
    po_required: bool
    customer_reference_required: bool
    default_delivery_time_type: TimeType | None


class OrdersContact(BaseModel):
    id: UUID
    name: str
    title: str | None


class OrdererLookup(CustomerLookup):
    # The primary contact for orders: the order form fills it in with the orderer (D150).
    orders_contact: OrdersContact | None


class DepartmentLookup(BaseModel):
    id: UUID
    name: str


class ContactLookup(BaseModel):
    id: UUID
    name: str
    title: str | None
    role: ContactRole
    # None for a viewer: `contact_details_visible` tells it from a missing one (D150).
    phone: str | None
    email: str | None
    contact_details_visible: bool
    language: str | None
    is_primary: bool


class LocationLookup(BaseModel):
    id: UUID
    name: str
    type: LocationType
    customer_id: UUID | None
    address: str | None
    postal_code: str | None
    city: str | None
    country: str
    timezone: str
    booking_required: bool
    requires_pickup_reference: bool
    requires_delivery_reference: bool


class EarlierConsignee(BaseModel):
    """A consignee and a delivery place the shipper has sent goods to (D149)."""

    consignee: CustomerLookup
    delivery_location: LocationLookup


class LookupPage[T](BaseModel):
    items: list[T]
