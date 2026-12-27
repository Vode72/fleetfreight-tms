"""Order services: the whole order as plain values, its validation input, and the writes of
2C-1a and 2C-1b (create, replace, confirm, cancel, copy, move, delete) with their change log (D129).

The API builds on these, and so does the demo seed (confirmation). The rules stay in the domain
modules (`order_states`, `order_validation`, `payer`, `departments`, `load_metrics`, `holds`,
`audit`); this module reads the rows the rules need and writes the result in the caller's
transaction (the caller commits). Every write leaves its change log entries with one request id.
"""

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from db.audit_log import write_audit
from db.models import (
    Contact,
    Customer,
    DangerousGood,
    Department,
    Hold,
    Location,
    Order,
    OrderLine,
    OrderNode,
    TemperatureRequirement,
    Trip,
    User,
)
from db.order_codes import allocate_order_code
from domain.audit import (
    AuditEntityType,
    AuditEntry,
    create_entry,
    delete_entry,
    new_request_id,
    to_json,
    update_entries,
)
from domain.departments import (
    DepartmentChoice,
    DepartmentSource,
    move_department,
    suggest_department,
)
from domain.holds import EffectiveHold, HoldCategory, HoldType, effective_holds_for_order
from domain.holds import Hold as DomainHold
from domain.load_metrics import LineLoad, compute_metrics, total_quantity
from domain.order_required import OrderChoices, required_fields
from domain.order_states import (
    CONFIRMED_STATES,
    DEPARTMENT_FIELD,
    NotEditable,
    OrderStatus,
    editable_fields,
    ensure_deletable,
    ensure_editable,
    is_in_planning,
    transition,
)
from domain.order_validation import (
    DangerousGoodInput,
    Finding,
    LineInput,
    OrderInput,
    Place,
    TemperatureInput,
    Window,
    blocking_findings,
    new_package_type_findings,
    new_warnings,
    validate_for_confirmation,
    validate_for_save,
)
from domain.orders import (
    CONFIRMED_SNAPSHOT_DERIVED_FIELDS,
    CONFIRMED_SNAPSHOT_FIELDS,
    CONFIRMED_SNAPSHOT_TEMPERATURE_FIELDS,
    NOT_COPIED_FIELDS,
    GoodsCategory,
    Incoterm,
    InstructionVisibility,
    LoadType,
    OrderType,
    PalletType,
    PayerSource,
)
from domain.parties import CustomerType
from domain.payer import (
    InvoicedTo,
    PayerSuggestion,
    apply_derived_payer,
    party_paid_for,
    suggest_payer,
)
from domain.time_types import TimeBound, TimeType
from domain.trip_states import TripStatus

# --- the writable values ---------------------------------------------------------------------

# Order columns a user writes (POST, PUT); the rest belong to the state machine and the system.
ORDER_FIELDS: tuple[str, ...] = (
    "order_type",
    "load_type",
    "customer_id",
    "contact_id",
    "payer_customer_id",
    "payer_source",
    "payer_party_customer_id",
    "department_id",
    "department_source",
    "shipper_customer_id",
    "consignee_customer_id",
    "pickup_location_id",
    "delivery_location_id",
    "pickup_earliest_date",
    "pickup_earliest_time",
    "pickup_latest_date",
    "pickup_latest_time",
    "delivery_earliest_date",
    "delivery_earliest_time",
    "delivery_latest_date",
    "delivery_latest_time",
    "delivery_time_type",
    "customer_reference",
    "po_number",
    "pickup_reference",
    "delivery_reference",
    "incoterm_code",
    "incoterm_place",
    "incoterm_version",
    "goods_category",
    "high_value_category",
    "pickup_tail_lift",
    "delivery_tail_lift",
    "xl_certified",
    "coil_well",
    "tir_cable",
    "top_loading",
    "min_internal_height_m",
    "customs_required",
    "declared_value_cents",
    "declared_value_currency",
    "note_internal",
    "note_carrier",
    "note_freight_exchange",
    "pickup_instruction",
    "pickup_instruction_visibility",
    "delivery_instruction",
    "delivery_instruction_visibility",
    "delivery_notice_required",
)
LINE_FIELDS: tuple[str, ...] = (
    "description",
    "package_type",
    "quantity",
    "inner_quantity",
    "inner_package_type",
    "pallet_type",
    "length_cm",
    "width_cm",
    "height_cm",
    "weight_kg",
    "volume_m3",
    "declared_ldm",
    "declared_pallet_places",
    "stackable",
    "marks",
    "odour_emitting",
    "odour_sensitive",
)
DANGEROUS_GOODS_FIELDS: tuple[str, ...] = (
    "un_number",
    "proper_shipping_name",
    "hazard_class",
    "subsidiary_hazards",
    "packing_group",
    "package_count",
    "package_type",
    "quantity",
    "quantity_unit",
    "transport_category",
    "tunnel_code",
    "environmentally_hazardous",
    "limited_quantity",
    "excepted_quantity",
)
TEMPERATURE_FIELDS: tuple[str, ...] = (
    "temp_setpoint_c",
    "temp_min_c",
    "temp_max_c",
    "temp_tolerance_min",
    "precool_required",
    "gdp",
)
# Free text fields scanned for T25 hints, by their path in the order.
_FREE_TEXT_FIELDS = (
    "note_internal",
    "note_carrier",
    "note_freight_exchange",
    "pickup_instruction",
    "delivery_instruction",
)


@dataclass
class OrderData:
    """A whole order as plain values: the order's writable columns, its lines and dangerous goods
    in order, and its temperature requirement.

    A line or a dangerous goods row may carry its `id` (an existing row; None for a new one). A
    dangerous goods row names its line by `line_index`, the position in `lines`, because a new
    line has no id yet.
    """

    fields: dict[str, Any]
    lines: list[dict[str, Any]] = field(default_factory=list)
    dangerous_goods: list[dict[str, Any]] = field(default_factory=list)
    temperature: dict[str, Any] | None = None


class ReferenceInvalid(ValueError):
    """A referenced row is missing, archived where a new choice must be active, or belongs to
    someone else (API: 422 with the code)."""

    def __init__(self, code: str, field_name: str) -> None:
        super().__init__(f"{field_name}: {code}")
        self.code = code
        self.field = field_name


class SaveBlocked(ValueError):
    """The values have blocking findings: nothing is saved (API: 422 `validation_failed`)."""

    code = "validation_failed"

    def __init__(self, findings: Sequence[Finding]) -> None:
        super().__init__(", ".join(f.code.value for f in findings))
        self.findings = list(findings)


class NewWarnings(ValueError):
    """The confirmation has warnings the user has not seen (D138); `findings` holds every current
    finding, to be shown again (API: 409)."""

    code = "new_warnings"

    def __init__(self, findings: Sequence[Finding]) -> None:
        super().__init__(self.code)
        self.findings = tuple(findings)


class OrderNotFound(LookupError):
    """No order with this id (API: 404)."""


class Stale(ValueError):
    """The order changed after the client read it (API: 409 `stale`)."""

    code = "stale"


def _pick(row: object, names: Sequence[str]) -> dict[str, Any]:
    return {name: getattr(row, name) for name in names}


def lock_order(session: Session, order_id: uuid.UUID) -> Order:
    """The order with a row lock for the rest of the transaction; LookupError when missing."""
    order = session.get(Order, order_id, with_for_update=True, populate_existing=True)
    if order is None:
        raise OrderNotFound(f"no order {order_id}")
    return order


def ensure_fresh(order: Order, expected_updated_at: datetime) -> None:
    """Raise Stale unless the client saw the current version (compare after `lock_order`)."""
    if order.updated_at != expected_updated_at:
        raise Stale("the order was changed by someone else")


def _lines(session: Session, order_id: uuid.UUID) -> list[OrderLine]:
    return list(
        session.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)
        )
    )


def _dangerous_goods(session: Session, order_id: uuid.UUID) -> list[DangerousGood]:
    return list(
        session.scalars(
            select(DangerousGood)
            .where(DangerousGood.order_id == order_id)
            .order_by(DangerousGood.created_at, DangerousGood.id)
        )
    )


def _temperature(session: Session, order_id: uuid.UUID) -> TemperatureRequirement | None:
    return session.scalar(
        select(TemperatureRequirement).where(TemperatureRequirement.order_id == order_id)
    )


def load_order_data(session: Session, order: Order) -> OrderData:
    """The stored order as `OrderData`, ids included."""
    lines = _lines(session, order.id)
    index = {line.id: position for position, line in enumerate(lines)}
    temperature = _temperature(session, order.id)
    return OrderData(
        fields=_pick(order, ORDER_FIELDS),
        lines=[{"id": line.id, **_pick(line, LINE_FIELDS)} for line in lines],
        dangerous_goods=[
            {
                "id": dg.id,
                "line_index": index.get(dg.order_line_id) if dg.order_line_id else None,
                **_pick(dg, DANGEROUS_GOODS_FIELDS),
            }
            for dg in _dangerous_goods(session, order.id)
        ],
        temperature=(
            {"id": temperature.id, **_pick(temperature, TEMPERATURE_FIELDS)}
            if temperature is not None
            else None
        ),
    )


# --- references --------------------------------------------------------------------------------

_CUSTOMER_FIELDS = (
    "customer_id",
    "payer_customer_id",
    "shipper_customer_id",
    "consignee_customer_id",
)
_LOCATION_FIELDS = ("pickup_location_id", "delivery_location_id")


def check_references(
    session: Session, data: OrderData, previous: Mapping[str, Any] | None = None
) -> None:
    """Every referenced customer, contact and place exists; a newly chosen one is not archived
    (an archived one kept unchanged from `previous` stays, D72); the contact is the orderer's."""
    previous = previous or {}

    def changed(name: str) -> bool:
        return data.fields.get(name) != previous.get(name)

    for name in _CUSTOMER_FIELDS:
        value = data.fields.get(name)
        if value is None:
            continue
        customer = session.get(Customer, value)
        code = "customer_invalid" if name == "customer_id" else "party_invalid"
        if customer is None or (customer.archived_at is not None and changed(name)):
            raise ReferenceInvalid(code, name)
    for name in _LOCATION_FIELDS:
        value = data.fields.get(name)
        if value is None:
            continue
        place = session.get(Location, value)
        if place is None or (place.archived_at is not None and changed(name)):
            raise ReferenceInvalid("location_invalid", name)
    contact_id = data.fields.get("contact_id")
    if contact_id is not None:
        contact = session.get(Contact, contact_id)
        if (
            contact is None
            or contact.customer_id != data.fields.get("customer_id")
            or (contact.archived_at is not None and changed("contact_id"))
        ):
            raise ReferenceInvalid("contact_invalid", "contact_id")
    department_id = data.fields.get(DEPARTMENT_FIELD)
    if department_id is not None:
        _check_department(session, department_id, new=changed(DEPARTMENT_FIELD))
    for position, dg in enumerate(data.dangerous_goods):
        line_index = dg.get("line_index")
        if line_index is not None and not 0 <= line_index < len(data.lines):
            raise ReferenceInvalid("line_reference_invalid", f"dangerous_goods[{position}]")


def _check_department(session: Session, department_id: uuid.UUID, *, new: bool) -> None:
    department = session.get(Department, department_id)
    if department is None or (department.archived_at is not None and new):
        raise ReferenceInvalid("department_invalid", DEPARTMENT_FIELD)


# --- department ----------------------------------------------------------------------------------


def _active_department(session: Session, department_id: uuid.UUID | None) -> uuid.UUID | None:
    department = session.get(Department, department_id) if department_id is not None else None
    return department.id if department is not None and department.archived_at is None else None


def department_suggestion(
    session: Session, customer_id: uuid.UUID | None, user_id: uuid.UUID | None
) -> DepartmentChoice:
    """The orderer's default department, else the user's own (D141); archived ones are passed."""
    customer = session.get(Customer, customer_id) if customer_id else None
    user = session.get(User, user_id) if user_id else None
    return suggest_department(
        _active_department(session, customer.default_department_id if customer else None),
        _active_department(session, user.department_id if user else None),
    )


def _set_department(
    session: Session,
    fields: dict[str, Any],
    user_id: uuid.UUID | None,
    *,
    stored: Mapping[str, Any] | None = None,
) -> None:
    """Store the suggested department unless the user chose one (`department_source` manual). A
    suggested one is suggested again only when the orderer changed or nothing is stored."""
    chosen, source = fields.get(DEPARTMENT_FIELD), fields.get("department_source")
    if chosen is not None and source == DepartmentSource.MANUAL.value:
        return
    if (
        stored is not None
        and stored.get(DEPARTMENT_FIELD) is not None
        and stored.get("department_source") == source
        and stored.get("customer_id") == fields.get("customer_id")
    ):
        fields[DEPARTMENT_FIELD] = stored[DEPARTMENT_FIELD]
        return
    suggestion = department_suggestion(session, fields.get("customer_id"), user_id)
    fields[DEPARTMENT_FIELD] = suggestion.department_id
    fields["department_source"] = suggestion.source.value if suggestion.source else None


# --- payer -------------------------------------------------------------------------------------

_PARTY_FIELDS = ("customer_id", "shipper_customer_id", "consignee_customer_id")


def invoiced_to(session: Session, fields: Mapping[str, Any]) -> dict[uuid.UUID, uuid.UUID]:
    """The paying companies of the order's parties, from the customer cards (D142)."""
    result = {}
    for name in _PARTY_FIELDS:
        party = session.get(Customer, fields[name]) if fields.get(name) else None
        if party is not None and party.invoice_customer_id is not None:
            result[party.id] = party.invoice_customer_id
    return result


def payer_suggestion(
    session: Session, fields: Mapping[str, Any], companies: InvoicedTo | None = None
) -> PayerSuggestion:
    """The suggested payer for these values (D130, D136, D140, D142)."""
    orderer = session.get(Customer, fields["customer_id"])
    if orderer is None:
        raise ReferenceInvalid("customer_invalid", "customer_id")
    code = fields.get("incoterm_code")
    return suggest_payer(
        order_type=OrderType(fields.get("order_type") or OrderType.GOODS),
        orderer_id=orderer.id,
        orderer_is_own_company=orderer.type == CustomerType.OWN_COMPANY.value,
        shipper_id=fields.get("shipper_customer_id"),
        consignee_id=fields.get("consignee_customer_id"),
        incoterm=Incoterm(code) if code else None,
        invoiced_to=invoiced_to(session, fields) if companies is None else companies,
    )


def resolve_payer(session: Session, fields: dict[str, Any]) -> PayerSuggestion:
    """Store the suggested payer unless the user chose one (`payer_source` manual), and the party
    it pays for (D142)."""
    companies = invoiced_to(session, fields)
    suggestion = payer_suggestion(session, fields, companies)
    source = PayerSource(fields.get("payer_source") or PayerSource.ORDER_RULE)
    payer, source = apply_derived_payer(fields.get("payer_customer_id"), source, suggestion)
    fields["payer_customer_id"], fields["payer_source"] = payer, source.value
    fields["payer_party_customer_id"] = (
        party_paid_for(
            payer,
            suggestion,
            shipper_id=fields.get("shipper_customer_id"),
            consignee_id=fields.get("consignee_customer_id"),
            orderer_id=fields["customer_id"],
            invoiced_to=companies,
        )
        if source is PayerSource.MANUAL
        else suggestion.party_id
    )
    return suggestion


# --- validation input --------------------------------------------------------------------------


def _bound(day: date | None, at: Any) -> TimeBound | None:
    return TimeBound(day, at) if day is not None else None


def _window(fields: Mapping[str, Any], prefix: str) -> Window:
    return Window(
        _bound(fields.get(f"{prefix}_earliest_date"), fields.get(f"{prefix}_earliest_time")),
        _bound(fields.get(f"{prefix}_latest_date"), fields.get(f"{prefix}_latest_time")),
    )


def _place(session: Session, location_id: uuid.UUID | None, role: str) -> Place:
    if location_id is None:
        return Place()
    location = session.get(Location, location_id)
    if location is None:
        return Place()
    required = (
        location.requires_pickup_reference
        if role == "pickup"
        else location.requires_delivery_reference
    )
    return Place(
        selected=True,
        timezone=ZoneInfo(location.timezone),
        booking_required=bool(location.booking_required),
        reference_required=bool(required),
    )


def domain_hold(row: Hold) -> DomainHold:
    return DomainHold(
        id=row.id,
        hold_type=HoldType(row.hold_type),
        category=HoldCategory(row.category),
        reason=row.reason,
        customer_id=row.customer_id,
        carrier_id=row.carrier_id,
        order_id=row.order_id,
        trip_id=row.trip_id,
        job_id=row.job_id,
        released_at=row.released_at,
    )


def trips_of_orders(
    session: Session, order_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """The trips each order is on, cancelled trips left out (their holds no longer concern it)."""
    rows = session.execute(
        select(OrderNode.order_id, OrderNode.trip_id)
        .join(Trip, Trip.id == OrderNode.trip_id)
        .where(OrderNode.order_id.in_(order_ids), Trip.status != TripStatus.CANCELLED.value)
        .distinct()
    )
    result: dict[uuid.UUID, set[uuid.UUID]] = {}
    for order_id, trip_id in rows:
        result.setdefault(order_id, set()).add(trip_id)
    return result


def effective_holds(
    session: Session, order_id: uuid.UUID | None, fields: Mapping[str, Any]
) -> list[EffectiveHold]:
    """The active holds that apply to the order: its own, its orderer's and payer's, and those of
    the trips it is on (D117)."""
    orderer, payer = fields.get("customer_id"), fields.get("payer_customer_id")
    if orderer is None:
        return []
    customers = [c for c in (orderer, payer) if c is not None]
    trips: set[uuid.UUID] = set()
    targets: list[ColumnElement[bool]] = [Hold.customer_id.in_(customers)]
    if order_id is not None:
        targets.append(Hold.order_id == order_id)
        trips = trips_of_orders(session, [order_id]).get(order_id, set())
        targets.append(Hold.trip_id.in_(trips))
    rows = session.scalars(
        select(Hold).where(or_(*targets), Hold.released_at.is_(None)).order_by(Hold.created_at)
    )
    return effective_holds_for_order(
        order_id or uuid.uuid4(), orderer, payer, [domain_hold(r) for r in rows], trips
    )


def _duplicate_open_order(
    session: Session, order_id: uuid.UUID | None, fields: Mapping[str, Any]
) -> bool:
    reference = fields.get("customer_reference")
    if not reference:
        return False
    planning = [s.value for s in OrderStatus if is_in_planning(s)]
    query = select(func.count()).where(
        Order.customer_id == fields.get("customer_id"),
        Order.customer_reference == reference,
        Order.status.in_(planning),
    )
    if order_id is not None:
        query = query.where(Order.id != order_id)
    return bool(session.scalar(query))


def _line_load(line: Mapping[str, Any]) -> LineLoad:
    pallet = line.get("pallet_type")
    return LineLoad(
        quantity=line.get("quantity"),
        pallet_type=PalletType(pallet) if pallet else None,
        length_cm=line.get("length_cm"),
        width_cm=line.get("width_cm"),
        height_cm=line.get("height_cm"),
        weight_kg=line.get("weight_kg"),
        volume_m3=line.get("volume_m3"),
        stackable=bool(line.get("stackable")),
        declared_ldm=line.get("declared_ldm"),
        declared_pallet_places=line.get("declared_pallet_places"),
    )


def line_loads(data: OrderData) -> list[LineLoad]:
    return [_line_load(line) for line in data.lines]


def order_input(
    session: Session,
    data: OrderData,
    *,
    status: OrderStatus,
    order_id: uuid.UUID | None,
    links: Mapping[str, uuid.UUID | None] | None = None,
    quote_valid_until: date | None = None,
    payer_notes: Sequence[Any] = (),
) -> OrderInput:
    """The order as `order_validation` reads it, with the facts it needs from other tables."""
    fields = data.fields
    links = links or {}
    # D138: the customer reference and PO requirements are the invoice approver's, so they are
    # read from the payer, and from the ordering customer while there is no payer.
    approver_id = fields.get("payer_customer_id") or fields.get("customer_id")
    approver = session.get(Customer, approver_id) if approver_id else None
    load_type, goods = fields.get("load_type"), fields.get("goods_category")
    time_type = fields.get("delivery_time_type")
    texts: dict[str, str | None] = {name: fields.get(name) for name in _FREE_TEXT_FIELDS}
    texts |= {
        f"lines[{i}].description": line.get("description") for i, line in enumerate(data.lines)
    }
    temperature = data.temperature
    return OrderInput(
        status=status,
        order_type=OrderType(fields.get("order_type") or OrderType.GOODS),
        load_type=LoadType(load_type) if load_type else None,
        pickup_place=_place(session, fields.get("pickup_location_id"), "pickup"),
        delivery_place=_place(session, fields.get("delivery_location_id"), "delivery"),
        pickup=_window(fields, "pickup"),
        delivery=_window(fields, "delivery"),
        delivery_time_type=TimeType(time_type) if time_type else None,
        payer_set=fields.get("payer_customer_id") is not None,
        payer_customer_id=fields.get("payer_customer_id"),
        department_set=fields.get(DEPARTMENT_FIELD) is not None,
        departments_exist=departments_exist(session),
        department_archived=_department_archived(session, fields.get(DEPARTMENT_FIELD)),
        shipper_set=fields.get("shipper_customer_id") is not None,
        consignee_set=fields.get("consignee_customer_id") is not None,
        po_number=fields.get("po_number"),
        customer_po_required=bool(approver and approver.po_required),
        customer_reference=fields.get("customer_reference"),
        customer_reference_required=bool(approver and approver.customer_reference_required),
        pickup_reference=fields.get("pickup_reference"),
        incoterm_code=fields.get("incoterm_code"),
        incoterm_place=fields.get("incoterm_place"),
        delivery_reference=fields.get("delivery_reference"),
        goods_category=GoodsCategory(goods) if goods else None,
        order_id=order_id,
        caused_by_order_id=links.get("caused_by_order_id"),
        copied_from_order_id=links.get("copied_from_order_id"),
        split_from_order_id=links.get("split_from_order_id"),
        declared_value_cents=fields.get("declared_value_cents"),
        min_internal_height_m=fields.get("min_internal_height_m"),
        declared_value_currency=fields.get("declared_value_currency"),
        lines=tuple(
            LineInput(
                load=_line_load(line),
                description=line.get("description"),
                package_type=line.get("package_type"),
                inner_quantity=line.get("inner_quantity"),
                inner_package_type=line.get("inner_package_type"),
                odour_emitting=bool(line.get("odour_emitting")),
                odour_sensitive=bool(line.get("odour_sensitive")),
            )
            for line in data.lines
        ),
        dangerous_goods=tuple(
            DangerousGoodInput(
                un_number=dg.get("un_number"),
                proper_shipping_name=dg.get("proper_shipping_name"),
                hazard_class=dg.get("hazard_class"),
                packing_group=dg.get("packing_group"),
                package_count=dg.get("package_count"),
                package_type=dg.get("package_type"),
                quantity=dg.get("quantity"),
                quantity_unit=dg.get("quantity_unit"),
                transport_category=dg.get("transport_category"),
                tunnel_code=dg.get("tunnel_code"),
                subsidiary_hazards=tuple(dg.get("subsidiary_hazards") or ()),
                limited_quantity=bool(dg.get("limited_quantity")),
                excepted_quantity=bool(dg.get("excepted_quantity")),
            )
            for dg in data.dangerous_goods
        ),
        temperature=(
            TemperatureInput(
                temperature.get("temp_setpoint_c"),
                temperature.get("temp_min_c"),
                temperature.get("temp_max_c"),
                temperature.get("temp_tolerance_min"),
            )
            if temperature is not None
            else None
        ),
        texts=texts,
        quote_valid_until=quote_valid_until,
        duplicate_open_order=_duplicate_open_order(session, order_id, fields),
        holds=tuple(effective_holds(session, order_id, fields)),
        payer_notes=tuple(payer_notes),
        payer_archived=_payer_archived(session, fields),
    )


def departments_exist(session: Session) -> bool:
    """Whether there is an active department to choose (D141)."""
    query = select(Department.id).where(Department.archived_at.is_(None)).limit(1)
    return session.scalar(query) is not None


def _department_archived(session: Session, department_id: uuid.UUID | None) -> bool:
    department = session.get(Department, department_id) if department_id is not None else None
    return department is not None and department.archived_at is not None


def _payer_archived(session: Session, fields: Mapping[str, Any]) -> bool:
    """D140 (21.12.2026): the payer, suggested or manual, has no active customer card."""
    payer_id = fields.get("payer_customer_id")
    if payer_id is None:
        return False
    payer = session.get(Customer, payer_id)
    return payer is not None and payer.archived_at is not None


def _links(order: Order | None) -> dict[str, uuid.UUID | None]:
    names = ("caused_by_order_id", "copied_from_order_id", "split_from_order_id")
    return {name: getattr(order, name) if order else None for name in names}


def findings_for(
    session: Session, order: Order, data: OrderData, *, today: date, now: datetime
) -> list[Finding]:
    """Everything to show on the order: the confirmation's findings (blocking and warnings).

    The payer suggestion's warnings apply only while the stored payer follows it (D136, D140).
    """
    notes: Sequence[Any] = ()
    if data.fields.get("payer_source") != PayerSource.MANUAL.value and data.fields.get(
        "customer_id"
    ):
        notes = payer_suggestion(session, data.fields).notes
    return validate_for_confirmation(
        order_input(
            session,
            data,
            status=OrderStatus(order.status),
            order_id=order.id,
            links=_links(order),
            quote_valid_until=order.quote_valid_until,
            payer_notes=notes,
        ),
        today=today,
        now=now,
    )


_ROW_PATH = re.compile(r"(lines|dangerous_goods)\[(\d+)\](.*)")


def _finding_key(finding: Finding, data: OrderData) -> tuple[str, str | None]:
    """A finding's identity across two versions of an order: a row is named by its id, not by
    its position, so removing or moving a row does not make an old finding look new. A row
    without an id is new, and so are its findings."""
    match = _ROW_PATH.fullmatch(finding.path or "")
    if match is None:
        return finding.code.value, finding.path
    name, position, rest = match.groups()
    rows = data.lines if name == "lines" else data.dangerous_goods
    row_id = rows[int(position)].get("id")
    return finding.code.value, f"{name}[{row_id or f'new {position}'}]{rest}"


def _check_save(
    session: Session,
    data: OrderData,
    *,
    status: OrderStatus,
    order: Order | None,
    today: date,
    stored: OrderData | None = None,
) -> None:
    """Refuse values the database would refuse: the save findings, and for a confirmed order
    every new blocking confirmation finding (its required values stay required)."""

    def source(of: OrderData) -> OrderInput:
        return order_input(
            session,
            of,
            status=status,
            order_id=order.id if order else None,
            links=_links(order),
            quote_valid_until=order.quote_valid_until if order else None,
        )

    # A confirmed order keeps its required values while it may change them (a delivered order
    # too: a new payer may want a PO, D138). A finding that came up after the confirmation (say
    # the customer now wants a PO) must not stop other changes from being saved: only findings
    # the stored order did not already have are refused.
    if status in CONFIRMED_STATES and editable_fields(status):
        blocking = blocking_findings(validate_for_confirmation(source(data), today=today))
        if stored is not None and blocking:
            before = {
                _finding_key(f, stored)
                for f in blocking_findings(validate_for_confirmation(source(stored), today=today))
            }
            blocking = [f for f in blocking if _finding_key(f, data) not in before]
    else:
        blocking = blocking_findings(validate_for_save(source(data)))
    if blocking:
        raise SaveBlocked(blocking)


def _check_package_types(data: OrderData, stored: OrderData | None = None) -> None:
    """New package types come from the list (D149). A copy keeps its source's old texts."""
    known = {line["id"]: line for line in stored.lines} if stored else {}
    findings = [
        finding
        for index, line in enumerate(data.lines)
        for finding in new_package_type_findings(index, line, known.get(line.get("id")))
    ]
    if findings:
        raise SaveBlocked(findings)


def required_fields_for(
    session: Session, fields: Mapping[str, Any], choices: OrderChoices
) -> list[str]:
    """The fields the confirmation requires with these choices (D149). The payer who may want a
    PO number is the one a save would store. Raises ReferenceInvalid."""
    values = dict(fields)
    if values.get("customer_id") is not None:
        resolve_payer(session, values)
        approver = session.get(Customer, values["payer_customer_id"] or values["customer_id"])
        choices = replace(choices, po_required=bool(approver and approver.po_required))
    return required_fields(choices)


# --- writes ------------------------------------------------------------------------------------


def _row_values(row: object, ignore: Sequence[str] = ()) -> dict[str, Any]:
    return {k: v for k, v in column_values(row).items() if k not in ignore}


def _touch(order: Order, changed_by: uuid.UUID | None) -> None:
    order.updated_by = changed_by
    # The clock, not the transaction start: a version that waited for the row lock is newer.
    order.updated_at = func.clock_timestamp()


def _pick_map(values: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    return {name: values.get(name) for name in names if name in values}


def _defaults(values: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    """Booleans default to False and the subsidiary hazards to an empty list."""
    result = _pick_map(values, names)
    for name in names:
        if result.get(name) is None and name in _BOOLEAN_DEFAULTS:
            result[name] = _BOOLEAN_DEFAULTS[name]
    return result


_BOOLEAN_DEFAULTS: dict[str, Any] = dict.fromkeys(
    (
        "pickup_tail_lift",
        "delivery_tail_lift",
        "xl_certified",
        "coil_well",
        "tir_cable",
        "top_loading",
        "customs_required",
        "delivery_notice_required",
        "stackable",
        "odour_emitting",
        "odour_sensitive",
        "environmentally_hazardous",
        "limited_quantity",
        "excepted_quantity",
        "precool_required",
        "gdp",
    ),
    False,
) | {
    "subsidiary_hazards": [],
    # D99: a new order's instructions go on the printout.
    "pickup_instruction_visibility": InstructionVisibility.PRINT.value,
    "delivery_instruction_visibility": InstructionVisibility.PRINT.value,
    "order_type": OrderType.GOODS.value,
    "payer_source": PayerSource.ORDER_RULE.value,
    "incoterm_version": "2020",
}


# Kept from the stored order when a save leaves them out.
_KEPT_FIELDS = (
    "pickup_instruction_visibility",
    "delivery_instruction_visibility",
    "payer_customer_id",
    "payer_source",
    "department_id",
    "department_source",
)


def _insert_children(
    session: Session, order_id: uuid.UUID, data: OrderData
) -> list[tuple[AuditEntityType, object]]:
    rows: list[tuple[AuditEntityType, object]] = []
    lines = []
    for position, values in enumerate(data.lines, start=1):
        line = OrderLine(order_id=order_id, line_no=position, **_defaults(values, LINE_FIELDS))
        session.add(line)
        lines.append(line)
        rows.append((AuditEntityType.ORDER_LINE, line))
    session.flush()
    for values in data.dangerous_goods:
        index = values.get("line_index")
        dg = DangerousGood(
            order_id=order_id,
            # The read order follows the creation time: each row gets its own clock reading.
            created_at=func.clock_timestamp(),
            order_line_id=lines[index].id if index is not None else None,
            **_defaults(values, DANGEROUS_GOODS_FIELDS),
        )
        session.add(dg)
        rows.append((AuditEntityType.DANGEROUS_GOODS, dg))
    if data.temperature is not None:
        temperature = TemperatureRequirement(
            order_id=order_id, **_defaults(data.temperature, TEMPERATURE_FIELDS)
        )
        session.add(temperature)
        rows.append((AuditEntityType.TEMPERATURE_REQUIREMENTS, temperature))
    session.flush()
    return rows


def _create_entries(
    order: Order, children: Sequence[tuple[AuditEntityType, object]]
) -> list[AuditEntry]:
    entries = [create_entry(AuditEntityType.ORDER, order.id, column_values(order))]
    entries += [create_entry(kind, row.id, column_values(row)) for kind, row in children]  # type: ignore[attr-defined]
    return entries


def create_order(
    session: Session,
    data: OrderData,
    *,
    changed_by: uuid.UUID | None,
    today: date,
    copied_from_order_id: uuid.UUID | None = None,
) -> Order:
    """Save a new draft (D131) with its rows and a create entry per row in the change log.

    Only the orderer is required. The payer is suggested (D140) unless chosen by hand; a
    missing delivery time type starts from the customer's default (D80).
    Raises ReferenceInvalid and SaveBlocked.
    """
    fields = {**_defaults(data.fields, ORDER_FIELDS)}
    data = OrderData(fields, data.lines, data.dangerous_goods, data.temperature)
    check_references(session, data)
    resolve_payer(session, fields)
    _set_department(session, fields, changed_by)
    if fields.get("delivery_time_type") is None:
        customer = session.get(Customer, fields["customer_id"])
        if customer is not None:
            fields["delivery_time_type"] = customer.default_delivery_time_type
    _check_package_types(data)
    _check_save(session, data, status=OrderStatus.DRAFT, order=None, today=today)

    order = Order(
        **fields,
        status=OrderStatus.DRAFT.value,
        copied_from_order_id=copied_from_order_id,
        created_by=changed_by,
        updated_by=changed_by,
    )
    session.add(order)
    session.flush()
    children = _insert_children(session, order.id, data)
    session.refresh(order)
    write_audit(
        session,
        _create_entries(order, children),
        changed_by=changed_by,
        request_id=new_request_id(),
    )
    return order


# The values the suggested payer follows (`payer.suggest_payer`).
_PAYER_INPUTS = (
    "order_type",
    "customer_id",
    "shipper_customer_id",
    "consignee_customer_id",
    "incoterm_code",
)
_FOLLOWING = frozenset({PayerSource.INCOTERM.value, PayerSource.ORDER_RULE.value})


def _keep_or_derive_payer(
    session: Session, stored: Mapping[str, Any], fields: dict[str, Any]
) -> None:
    """A suggested payer is suggested again only when what it follows changed (rule 8: a save of
    a note never changes an agreed payer by itself); a manual payer is the user's choice. The
    party it pays for stays with it, whatever the customer cards say now (D142)."""
    unchanged = all(stored.get(n) == fields.get(n) for n in _PAYER_INPUTS)
    if (
        unchanged
        and fields.get("payer_source") == stored.get("payer_source") == PayerSource.MANUAL.value
        and stored.get("payer_customer_id") is not None
        and fields.get("payer_customer_id") == stored.get("payer_customer_id")
    ):
        fields["payer_party_customer_id"] = stored.get("payer_party_customer_id")
        return
    if (
        unchanged
        and fields.get("payer_source") in _FOLLOWING
        and stored.get("payer_source") == fields.get("payer_source")
        and stored.get("payer_customer_id") is not None
    ):
        fields["payer_customer_id"] = stored["payer_customer_id"]
        fields["payer_party_customer_id"] = stored.get("payer_party_customer_id")
        return
    resolve_payer(session, fields)


def _changed_fields(old: OrderData, new: OrderData) -> list[str]:
    """The names of the changed order fields, `lines.<field>` for a changed value on the same
    lines, `lines` when lines were added, removed or reordered, and `dangerous_goods` and
    `temperature` when anything in them changed (for the state's editing rule)."""
    changed = [
        name
        for name in ORDER_FIELDS
        # The party a payer pays for only follows the payer and the parties, which are here (D142).
        if name != "payer_party_customer_id"
        and update_entries(
            AuditEntityType.ORDER,
            uuid.UUID(int=0),
            {name: old.fields.get(name)},
            {name: new.fields.get(name)},
        )
    ]

    def comparable(rows: Sequence[Mapping[str, Any]], names: Sequence[str]) -> list[Any]:
        return [to_json({n: r.get(n) for n in ("id", "line_index", *names)}) for r in rows]

    if [r.get("id") for r in old.lines] != [r.get("id") for r in new.lines]:
        changed.append("lines")
    else:
        # The same lines in the same order: name the changed values (a delivered order may
        # still correct some of them, D138).
        changed += [
            f"lines.{name}"
            for name in LINE_FIELDS
            if comparable(old.lines, (name,)) != comparable(new.lines, (name,))
        ]
    # Dangerous goods rows have no position of their own: compare them as a set.
    if sorted(comparable(old.dangerous_goods, DANGEROUS_GOODS_FIELDS), key=str) != sorted(
        comparable(new.dangerous_goods, DANGEROUS_GOODS_FIELDS), key=str
    ):
        changed.append("dangerous_goods")
    old_temp = [old.temperature] if old.temperature else []
    new_temp = [new.temperature] if new.temperature else []
    if comparable(old_temp, TEMPERATURE_FIELDS) != comparable(new_temp, TEMPERATURE_FIELDS):
        changed.append("temperature")
    return changed


def _normalize_ids(stored: OrderData, data: OrderData) -> None:
    """Every row id in `data` must be a row of this order; raise ReferenceInvalid otherwise."""
    for name, rows, existing in (
        ("lines", data.lines, {r["id"] for r in stored.lines}),
        ("dangerous_goods", data.dangerous_goods, {r["id"] for r in stored.dangerous_goods}),
    ):
        seen: set[uuid.UUID] = set()
        for position, row in enumerate(rows):
            row_id = row.get("id")
            if row_id is None:
                continue
            if row_id not in existing or row_id in seen:
                raise ReferenceInvalid("line_reference_invalid", f"{name}[{position}].id")
            seen.add(row_id)
    if data.temperature is not None and stored.temperature is not None:
        data.temperature["id"] = stored.temperature["id"]
    elif data.temperature is not None:
        data.temperature["id"] = None


def replace_order(
    session: Session,
    order: Order,
    data: OrderData,
    *,
    changed_by: uuid.UUID | None,
    today: date,
) -> uuid.UUID | None:
    """Replace the order's values, lines, dangerous goods and temperature with `data`.

    Call after `lock_order` and `ensure_fresh`. The state decides what may change (NotEditable,
    D138). Raises ReferenceInvalid and SaveBlocked; nothing is written then. Logs one update entry
    per changed field and a create or delete entry per added or removed row. Returns the request
    id, or None when nothing changed (the order is not touched then).
    """
    status = OrderStatus(order.status)
    if not editable_fields(status):
        raise NotEditable(status, [], frozenset())
    stored = load_order_data(session, order)
    # Left out of the request, these keep the stored value: a default would turn an internal
    # instruction into a printed one, or suggest an agreed payer again, unnoticed.
    kept = {name: stored.fields[name] for name in _KEPT_FIELDS if name not in data.fields}
    fields = {**_defaults({**data.fields, **kept}, ORDER_FIELDS)}
    data = OrderData(fields, data.lines, data.dangerous_goods, data.temperature)
    _normalize_ids(stored, data)
    check_references(session, data, stored.fields)
    _keep_or_derive_payer(session, stored.fields, fields)
    if status not in CONFIRMED_STATES:
        _set_department(session, fields, changed_by, stored=stored.fields)
    else:
        # D141: only `move_order_department` changes it now; another value is refused below.
        fields["department_source"] = stored.fields["department_source"]
    # Unwritten defaults compare equal to the stored ones (e.g. an omitted boolean).
    data.lines = [{**_defaults(line, LINE_FIELDS), "id": line.get("id")} for line in data.lines]
    data.dangerous_goods = [
        {
            **_defaults(dg, DANGEROUS_GOODS_FIELDS),
            "id": dg.get("id"),
            "line_index": dg.get("line_index"),
        }
        for dg in data.dangerous_goods
    ]
    if data.temperature is not None:
        data.temperature = {
            **_defaults(data.temperature, TEMPERATURE_FIELDS),
            "id": data.temperature.get("id"),
        }
    changed = _changed_fields(stored, data)
    ensure_editable(status, changed)
    if not changed:
        return None
    _check_package_types(data, stored)
    _check_save(session, data, status=status, order=order, today=today, stored=stored)

    request_id = new_request_id()
    entries = update_entries(
        AuditEntityType.ORDER,
        order.id,
        {n: stored.fields.get(n) for n in ORDER_FIELDS},
        {n: fields.get(n) for n in ORDER_FIELDS},
    )
    entries += _replace_children(session, order, stored, data)
    for name in ORDER_FIELDS:
        setattr(order, name, fields.get(name))
    _touch(order, changed_by)
    session.flush()
    session.refresh(order)
    write_audit(session, entries, changed_by=changed_by, request_id=request_id)
    return request_id


def _replace_children(
    session: Session, order: Order, stored: OrderData, data: OrderData
) -> list[AuditEntry]:
    entries: list[AuditEntry] = []
    old_lines = {line.id: line for line in _lines(session, order.id)}
    old_dgs = {dg.id: dg for dg in _dangerous_goods(session, order.id)}
    before_lines = {k: _row_values(v) for k, v in old_lines.items()}
    before_dgs = {k: _row_values(v) for k, v in old_dgs.items()}
    kept_lines = {row["id"] for row in data.lines if row.get("id")}
    kept_dgs = {row["id"] for row in data.dangerous_goods if row.get("id")}

    # 1. dangerous goods let go of their lines; removed ones are deleted
    for dg_id, dg in old_dgs.items():
        if dg_id in kept_dgs:
            dg.order_line_id = None
        else:
            entries.append(delete_entry(AuditEntityType.DANGEROUS_GOODS, dg_id, before_dgs[dg_id]))
            session.delete(dg)
    session.flush()
    # 2. removed lines are deleted; kept lines move past every number in use, then renumber
    for line_id, line in old_lines.items():
        if line_id not in kept_lines:
            entries.append(delete_entry(AuditEntityType.ORDER_LINE, line_id, before_lines[line_id]))
            session.delete(line)
    session.flush()
    offset = max([line.line_no for line in old_lines.values()] + [0]) + len(data.lines) + 1
    for position, line_id in enumerate(kept_lines):
        old_lines[line_id].line_no = offset + position
    session.flush()
    resolved: list[OrderLine] = []
    new_lines: list[OrderLine] = []
    for position, values in enumerate(data.lines, start=1):
        if values.get("id"):
            line = old_lines[values["id"]]
            line.line_no = position
            for name in LINE_FIELDS:
                setattr(line, name, values.get(name))
        else:
            line = OrderLine(order_id=order.id, line_no=position, **_pick_map(values, LINE_FIELDS))
            session.add(line)
            new_lines.append(line)
        resolved.append(line)
    session.flush()
    # 3. dangerous goods with their resolved lines
    new_dgs: list[DangerousGood] = []
    for values in data.dangerous_goods:
        index = values.get("line_index")
        dg_line = resolved[index].id if index is not None else None
        if values.get("id"):
            dg = old_dgs[values["id"]]
            for name in DANGEROUS_GOODS_FIELDS:
                setattr(dg, name, values.get(name))
            dg.order_line_id = dg_line
        else:
            dg = DangerousGood(
                order_id=order.id,
                created_at=func.clock_timestamp(),
                order_line_id=dg_line,
                **_pick_map(values, DANGEROUS_GOODS_FIELDS),
            )
            session.add(dg)
            new_dgs.append(dg)
    # 4. the temperature requirement: added, changed or removed
    temperature = _temperature(session, order.id)
    if temperature is not None and data.temperature is None:
        entries.append(
            delete_entry(
                AuditEntityType.TEMPERATURE_REQUIREMENTS, temperature.id, _row_values(temperature)
            )
        )
        session.delete(temperature)
        temperature = None
    elif temperature is not None and data.temperature is not None:
        before = _row_values(temperature)
        for name in TEMPERATURE_FIELDS:
            setattr(temperature, name, data.temperature.get(name))
        session.flush()
        entries += _updates(AuditEntityType.TEMPERATURE_REQUIREMENTS, temperature, before)
    elif data.temperature is not None:
        temperature = TemperatureRequirement(
            order_id=order.id, **_pick_map(data.temperature, TEMPERATURE_FIELDS)
        )
        session.add(temperature)
        session.flush()
        entries.append(
            create_entry(
                AuditEntityType.TEMPERATURE_REQUIREMENTS, temperature.id, column_values(temperature)
            )
        )
    session.flush()
    for line_id in kept_lines:
        entries += _updates(AuditEntityType.ORDER_LINE, old_lines[line_id], before_lines[line_id])
    entries += [
        create_entry(AuditEntityType.ORDER_LINE, line.id, column_values(line)) for line in new_lines
    ]
    for dg_id in kept_dgs:
        entries += _updates(AuditEntityType.DANGEROUS_GOODS, old_dgs[dg_id], before_dgs[dg_id])
    entries += [
        create_entry(AuditEntityType.DANGEROUS_GOODS, d.id, column_values(d)) for d in new_dgs
    ]
    return entries


def _updates(kind: AuditEntityType, row: Any, before: Mapping[str, Any]) -> list[AuditEntry]:
    after = _row_values(row)
    return update_entries(kind, row.id, before, after)


def confirmed_snapshot(before: Mapping[str, Any], data: OrderData) -> dict[str, Any]:
    """The agreed values at confirmation (D138): the order columns of `CONFIRMED_SNAPSHOT_FIELDS`,
    the temperature limits, whether there are dangerous goods, and the load totals as they were
    computed then (the metrics are not stored, so a later factor change does not alter them)."""
    loads = line_loads(data)
    metrics = compute_metrics(loads)
    temperature = data.temperature or {}
    derived: dict[str, Any] = {
        "has_dg": bool(data.dangerous_goods),
        "total_quantity": total_quantity(loads),
        "actual_weight_kg": metrics.actual_weight_kg,
        "chargeable_weight_kg": metrics.chargeable_weight_kg,
        "ldm": metrics.ldm,
        "volume_m3": metrics.volume_m3,
        "pallet_places": metrics.pallet_places,
    }
    assert tuple(derived) == CONFIRMED_SNAPSHOT_DERIVED_FIELDS
    return {
        **{key: before[key] for key in CONFIRMED_SNAPSHOT_FIELDS},
        **{key: temperature.get(key) for key in CONFIRMED_SNAPSHOT_TEMPERATURE_FIELDS},
        **derived,
    }


def confirm_order(
    session: Session,
    order: Order,
    *,
    changed_by: uuid.UUID | None,
    today: date,
    now: datetime,
    shown: Sequence[tuple[str, str | None, str | None]] | None = None,
) -> list[Finding]:
    """Confirm a draft, a quote or a received order (-> open, D124, D131).

    Blocking findings raise SaveBlocked before the code is reserved, so a refused confirmation
    leaves no gap; so does a warning that is not among `shown` (NewWarnings), when the warnings
    the user saw are given. Otherwise the code is reserved in this transaction
    (`db/order_codes.py`), and the confirmation time, person and snapshot of the agreed values
    (T7) are set. A forbidden transition raises ForbiddenTransition. Returns the warnings shown
    at confirmation.
    """
    current = OrderStatus(order.status)
    target = transition(current, OrderStatus.OPEN)
    data = load_order_data(session, order)
    findings = findings_for(session, order, data, today=today, now=now)
    blocking = blocking_findings(findings)
    if blocking:
        raise SaveBlocked(blocking)
    if shown is not None and new_warnings(findings, shown):
        raise NewWarnings(findings)

    before = column_values(order)
    # Reserve the code before changing the order: the reservation's queries flush the session.
    code = allocate_order_code(session)
    order.status = target.value
    order.order_code = code
    order.confirmed_at = now
    order.confirmed_by = changed_by
    order.confirmed_snapshot = to_json(confirmed_snapshot(before, data))
    _touch(order, changed_by)
    session.flush()
    session.refresh(order)
    entries = update_entries(AuditEntityType.ORDER, order.id, before, column_values(order))
    write_audit(session, entries, changed_by=changed_by, request_id=new_request_id())
    return findings


def move_order_department(
    session: Session,
    order: Order,
    department_id: uuid.UUID,
    reason: str | None,
    *,
    changed_by: uuid.UUID | None,
) -> None:
    """Move a confirmed order to another department, or give it its first one (D141).

    Call after `lock_order` and `ensure_fresh`. The change and its reason go to the change log;
    the confirmation snapshot stays. Raises NotEditable (409), DepartmentUnchanged,
    DepartmentReasonRequired and ReferenceInvalid (422).
    """
    logged = move_department(OrderStatus(order.status), order.department_id, department_id, reason)
    _check_department(session, department_id, new=True)
    before = column_values(order)
    order.department_id = department_id
    order.department_source = DepartmentSource.MANUAL.value
    _touch(order, changed_by)
    session.flush()
    session.refresh(order)
    entries = [
        replace(entry, reason=logged) if entry.field == DEPARTMENT_FIELD else entry
        for entry in update_entries(AuditEntityType.ORDER, order.id, before, column_values(order))
    ]
    write_audit(session, entries, changed_by=changed_by, request_id=new_request_id())


def cancel_order(
    session: Session, order: Order, reason: str | None, *, changed_by: uuid.UUID | None
) -> None:
    """Cancel an order under D50 (from open, routed or planned) with a reason.

    Raises ForbiddenTransition (409) and ReasonRequired (422).
    """
    target = transition(OrderStatus(order.status), OrderStatus.CANCELLED, reason)
    before = column_values(order)
    order.status = target.value
    order.cancel_reason = (reason or "").strip()
    _touch(order, changed_by)
    session.flush()
    session.refresh(order)
    entries = update_entries(AuditEntityType.ORDER, order.id, before, column_values(order))
    write_audit(session, entries, changed_by=changed_by, request_id=new_request_id())


def copy_data(session: Session, source: Order) -> OrderData:
    """The values a copy starts from (D130, D138): everything but the fields in
    `NOT_COPIED_FIELDS`; the rows are copied without their ids, holds never."""
    data = load_order_data(session, source)
    fields = {k: v for k, v in data.fields.items() if k not in NOT_COPIED_FIELDS}
    return OrderData(
        fields=fields,
        lines=[{k: v for k, v in line.items() if k != "id"} for line in data.lines],
        dangerous_goods=[{k: v for k, v in dg.items() if k != "id"} for dg in data.dangerous_goods],
        temperature=(
            {k: v for k, v in data.temperature.items() if k != "id"} if data.temperature else None
        ),
    )


def copy_order(
    session: Session,
    source: Order,
    *,
    changed_by: uuid.UUID | None,
    today: date,
    given: Mapping[str, Any] | None = None,
) -> Order:
    """A new draft from any order (D138), with `copied_from_order_id`; the source stays as it is.
    `given` holds the copy's own values: its windows and the customer's reference.

    A department that has been archived since is suggested again (D141). Any other reference
    that has been archived since is still copied: the draft only shows the finding
    when someone saves it with another choice (an archived row is not chosen anew, D72).
    """
    data = copy_data(session, source)
    fields = {**_defaults({**data.fields, **(given or {})}, ORDER_FIELDS)}
    data = OrderData(fields, data.lines, data.dangerous_goods, data.temperature)
    check_references(session, data, previous=data.fields)
    resolve_payer(session, fields)
    # The copy keeps the department; a source without an active one gets a suggestion (D141).
    if _active_department(session, fields[DEPARTMENT_FIELD]) is None:
        fields[DEPARTMENT_FIELD] = fields["department_source"] = None
    _set_department(session, fields, changed_by, stored=data.fields)
    _check_save(session, data, status=OrderStatus.DRAFT, order=None, today=today)
    order = Order(
        **fields,
        status=OrderStatus.DRAFT.value,
        copied_from_order_id=source.id,
        created_by=changed_by,
        updated_by=changed_by,
    )
    session.add(order)
    session.flush()
    children = _insert_children(session, order.id, data)
    session.refresh(order)
    write_audit(
        session,
        _create_entries(order, children),
        changed_by=changed_by,
        request_id=new_request_id(),
    )
    return order


def column_values(row: object) -> dict[str, Any]:
    """The column values of a mapped row, for a change log entry."""
    mapper = row.__mapper__  # type: ignore[attr-defined]
    return {column.key: getattr(row, column.key) for column in mapper.column_attrs}


def delete_order(
    session: Session, order_id: uuid.UUID, *, changed_by: uuid.UUID | None
) -> uuid.UUID:
    """Delete a draft or a quote and leave a deletion mark with the old values in the change log.

    One mark per deleted row: the order, each line, each dangerous goods row and the temperature
    requirement (D129, D131). The marks keep their `entity_id` without a foreign key, so they
    outlive the rows. Orders that copy it or were caused by it lose that reference (`ON DELETE SET
    NULL`); each cleared reference is logged as an update of the referring order, before the
    deletion. Raises `NotDeletable` (API: 409) for any other state and `DeletionBlocked` (API:
    409) while an order split from it or a hold on it exists, so the database never has to refuse.
    Returns the request id of the log entries. The caller commits; both the deletion and the log
    are in its transaction.
    """
    order = session.get(Order, order_id, with_for_update=True)
    if order is None:
        raise OrderNotFound(f"no order {order_id}")
    split_orders = session.scalar(
        select(func.count()).select_from(Order).where(Order.split_from_order_id == order_id)
    )
    holds = session.scalar(select(func.count()).select_from(Hold).where(Hold.order_id == order_id))
    ensure_deletable(OrderStatus(order.status), split_orders=split_orders or 0, holds=holds or 0)

    request_id = new_request_id()
    entries = []
    # The references the deletion clears (ON DELETE SET NULL), logged as updates of the referrers.
    referrers = session.scalars(
        select(Order)
        .where((Order.copied_from_order_id == order_id) | (Order.caused_by_order_id == order_id))
        .order_by(Order.created_at, Order.id)
    )
    for referrer in referrers:
        old = {
            "copied_from_order_id": referrer.copied_from_order_id,
            "caused_by_order_id": referrer.caused_by_order_id,
        }
        new = {name: (None if value == order_id else value) for name, value in old.items()}
        entries += update_entries(AuditEntityType.ORDER, referrer.id, old, new)
    children: list[tuple[AuditEntityType, Any]] = [
        (AuditEntityType.ORDER_LINE, line)
        for line in session.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)
        )
    ]
    children += [
        (AuditEntityType.DANGEROUS_GOODS, dg)
        for dg in session.scalars(select(DangerousGood).where(DangerousGood.order_id == order_id))
    ]
    children += [
        (AuditEntityType.TEMPERATURE_REQUIREMENTS, temp)
        for temp in session.scalars(
            select(TemperatureRequirement).where(TemperatureRequirement.order_id == order_id)
        )
    ]
    entries += [delete_entry(kind, row.id, column_values(row)) for kind, row in children]
    entries.append(delete_entry(AuditEntityType.ORDER, order.id, column_values(order)))
    write_audit(session, entries, changed_by=changed_by, request_id=request_id)

    # Children first: the composite foreign key from dangerous goods to the lines is not cascaded.
    for table in (DangerousGood, OrderLine, TemperatureRequirement):
        session.execute(delete(table).where(table.order_id == order_id))
    session.delete(order)
    session.flush()
    return request_id
