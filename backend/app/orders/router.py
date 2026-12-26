"""Order API (2C-1b, D130, D131, D138): list, create, read, replace, delete, confirm, copy,
cancel and history.

Every signed-in role reads; admins and planners write. The rules are the domain's (state chain,
validation, payer, load metrics, holds) and the writes are `db.orders` services, which log every
change in `audit_log` in the same transaction (D129). Responses carry the validation findings and
the allowed actions, so the UI has no second copy of either (D130).

Errors: 404 `order not found`; 409 `stale`, `not_editable` (with the fields that may change),
`not_deletable`, `deletion_blocked` (with the blocks), `forbidden_transition` (with the states);
422 `validation_failed` (with the findings), `reason_required` and the reference codes
`customer_invalid`, `party_invalid`, `contact_invalid`, `location_invalid`,
`line_reference_invalid` (with the field).
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AfterValidator
from sqlalchemy import and_, case, func, null, or_, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, aliased

from app.auth.deps import AuthContext, current_context, require_role
from app.orders import schemas as s
from app.search import best_match, match_rank, matches
from db.models import (
    AuditLog,
    Contact,
    Customer,
    DangerousGood,
    Department,
    Hold,
    Location,
    Order,
    OrderLine,
    TemperatureRequirement,
    User,
)
from db.orders import (
    LINE_FIELDS,
    NewWarnings,
    OrderData,
    OrderNotFound,
    ReferenceInvalid,
    SaveBlocked,
    Stale,
    cancel_order,
    confirm_order,
    copy_order,
    create_order,
    delete_order,
    domain_hold,
    effective_holds,
    ensure_fresh,
    findings_for,
    line_loads,
    load_order_data,
    lock_order,
    move_order_department,
    payer_suggestion,
    replace_order,
    required_fields_for,
    trips_of_orders,
)
from db.session import get_session
from domain.audit import AuditEntityType
from domain.departments import (
    DepartmentReasonRequired,
    DepartmentSource,
    DepartmentUnchanged,
    can_move_department,
    move_reason_required,
)
from domain.directions import DIRECTION_ENDS, HOME_COUNTRIES, OrderDirection, order_direction
from domain.holds import effective_holds_for_order
from domain.listing import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MAX_OFFSET,
    MAX_SEARCH_LENGTH,
    search_patterns,
    validate_search,
)
from domain.load_metrics import (
    compute_metrics,
    line_ldm,
    line_pallet_places,
    line_volume_m3,
    suggest_load_type,
    total_quantity,
)
from domain.money import cents_to_decimal, decimal_to_cents
from domain.order_required import DangerousGoodChoice, OrderChoices
from domain.order_states import (
    ALL_FIELDS,
    DEPARTMENT_FIELD,
    TERMINAL_STATES,
    DeletionBlocked,
    ForbiddenTransition,
    NotDeletable,
    NotEditable,
    OrderStatus,
    ReasonRequired,
    can_transition,
    editable_fields,
    is_deletable,
)
from domain.order_validation import Finding
from domain.orders import LoadType, one_day_window
from domain.parties import CustomerType
from domain.payer import carries_freight_terms, freight_terms_for
from domain.roles import Role, may_see_contact_details

router = APIRouter(tags=["orders"])

SessionDep = Annotated[Session, Depends(get_session)]
ReaderDep = Annotated[AuthContext, Depends(current_context)]
EditorDep = Annotated[AuthContext, Depends(require_role(Role.ADMIN, Role.PLANNER))]
LimitQuery = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
OffsetQuery = Annotated[int, Query(ge=0, le=MAX_OFFSET)]
SearchQuery = Annotated[
    Annotated[str, AfterValidator(validate_search)] | None, Query(max_length=MAX_SEARCH_LENGTH)
]

# The date a quote's validity is compared with: the company's local date (one time zone in v1).
COMPANY_TIMEZONE = "Europe/Helsinki"

_CHILD_TYPES = (
    AuditEntityType.ORDER_LINE.value,
    AuditEntityType.DANGEROUS_GOODS.value,
    AuditEntityType.TEMPERATURE_REQUIREMENTS.value,
)
_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "order not found"},
    409: {
        "description": (
            "stale, not_editable, not_deletable, deletion_blocked, forbidden_transition or"
            " new_warnings (findings)"
        )
    },
    422: {"description": "validation_failed (findings), reason_required or a reference code"},
}


def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    return _now().astimezone(ZoneInfo(COMPANY_TIMEZONE)).date()


def _finding(f: Finding) -> dict[str, Any]:
    return {"code": f.code.value, "severity": f.severity.value, "path": f.path, "detail": f.detail}


@contextmanager
def _writing(session: Session) -> Iterator[None]:
    """Turn the services' domain errors into HTTP errors; roll back on any of them, commit at
    the end. A database refusal mirrors a domain rule that should have caught it first."""
    try:
        yield
        session.commit()
    except OrderNotFound as error:
        session.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order not found") from error
    except Stale as error:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, Stale.code) from error
    except NotEditable as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": NotEditable.code,
                "fields": list(error.fields),
                "allowed_fields": sorted(error.allowed),
            },
        ) from error
    except NotDeletable as error:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NotDeletable.code) from error
    except DeletionBlocked as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": DeletionBlocked.code, "blocks": [b.value for b in error.blocks]},
        ) from error
    except ForbiddenTransition as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "forbidden_transition",
                "current": error.current.value,
                "target": error.target.value,
            },
        ) from error
    except DepartmentUnchanged as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, DepartmentUnchanged.code
        ) from error
    except (ReasonRequired, DepartmentReasonRequired) as error:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reason_required") from error
    except ReferenceInvalid as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": error.code, "field": error.field}
        ) from error
    except NewWarnings as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": NewWarnings.code, "findings": [_finding(f) for f in error.findings]},
        ) from error
    except SaveBlocked as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"code": SaveBlocked.code, "findings": [_finding(f) for f in error.findings]},
        ) from error
    except DataError as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "a value does not fit the database"
        ) from error
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "the row breaks a database rule"
        ) from error
    except BaseException:
        session.rollback()
        raise


# --- mapping (shapes only, no rules) -----------------------------------------------------------

# A PUT that leaves these out keeps the stored value instead of the new order's default (D99),
# and a pair only together: the payer and its source (D142: a changed customer card must not
# reach a confirmed order through a save that names no payer), the department and its (D141).
_KEPT_WHEN_LEFT_OUT = frozenset(
    {"pickup_instruction_visibility", "delivery_instruction_visibility"}
)
_DEPARTMENT_FIELDS = frozenset({"department_id", "department_source"})
_WINDOW_PARTS = ("earliest_date", "earliest_time", "latest_date", "latest_time")


def _to_data(body: s.OrderIn) -> OrderData:
    values = body.model_dump(
        exclude={"pickup", "delivery", "declared_value", "lines", "dangerous_goods", "temperature"}
    )
    # A department without its source is the user's choice: never dropped silently (D141).
    if body.department_id is not None and body.department_source is None:
        values["department_source"] = DepartmentSource.MANUAL
    for prefix, window in (("pickup", body.pickup), ("delivery", body.delivery)):
        for part in _WINDOW_PARTS:
            values[f"{prefix}_{part}"] = getattr(window, part)
    value = body.declared_value
    values["declared_value_cents"] = decimal_to_cents(value.amount) if value else None
    values["declared_value_currency"] = value.currency if value else None
    for name, item in values.items():
        if hasattr(item, "value"):  # enums are stored by value
            values[name] = item.value
    return OrderData(
        fields=values,
        lines=[_plain(line.model_dump()) for line in body.lines],
        dangerous_goods=[_plain(dg.model_dump()) for dg in body.dangerous_goods],
        temperature=body.temperature.model_dump() if body.temperature else None,
    )


def _plain(values: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.value if hasattr(v, "value") else v) for k, v in values.items()}


def _window(order: Order, prefix: str) -> s.WindowOut:
    return s.WindowOut(**{part: getattr(order, f"{prefix}_{part}") for part in _WINDOW_PARTS})


def _actions(current: OrderStatus, department_id: UUID | None) -> s.Actions:
    fields = editable_fields(current)
    return s.Actions(
        can_edit=bool(fields),
        editable_fields=None if (ALL_FIELDS in fields or not fields) else sorted(fields),
        can_confirm=can_transition(current, OrderStatus.OPEN),
        can_cancel=can_transition(current, OrderStatus.CANCELLED),
        can_delete=is_deletable(current),
        can_copy=True,
        can_move_department=can_move_department(current),
        move_reason_required=(can_move_department(current) and move_reason_required(department_id)),
    )


def _detail(session: Session, order: Order) -> s.OrderDetail:
    data = load_order_data(session, order)
    loads = line_loads(data)
    metrics = compute_metrics(loads)
    lines = list(
        session.scalars(
            select(OrderLine).where(OrderLine.order_id == order.id).order_by(OrderLine.line_no)
        )
    )
    dgs = list(
        session.scalars(
            select(DangerousGood)
            .where(DangerousGood.order_id == order.id)
            .order_by(DangerousGood.created_at, DangerousGood.id)
        )
    )
    temperature = session.scalar(
        select(TemperatureRequirement).where(TemperatureRequirement.order_id == order.id)
    )
    copied_from = (
        session.get(Order, order.copied_from_order_id) if order.copied_from_order_id else None
    )
    suggestion = payer_suggestion(session, data.fields)
    current = OrderStatus(order.status)
    return s.OrderDetail(
        **{name: getattr(order, name) for name in _DETAIL_COLUMNS},
        freight_terms=(
            freight_terms_for(
                order.payer_customer_id,
                order.shipper_customer_id,
                order.consignee_customer_id,
                order.payer_party_customer_id,
            )
            if carries_freight_terms(suggestion)
            else None
        ),
        pickup=_window(order, "pickup"),
        delivery=_window(order, "delivery"),
        declared_value=(
            s.DeclaredValue(
                amount=cents_to_decimal(order.declared_value_cents),
                currency=order.declared_value_currency,
            )
            if order.declared_value_cents is not None and order.declared_value_currency
            else None
        ),
        copied_from=(
            s.OrderRef(id=copied_from.id, order_code=copied_from.order_code)
            if copied_from
            else None
        ),
        lines=[
            s.OrderLineOut(
                **{
                    name: getattr(line, name)
                    for name in s.OrderLineOut.model_fields
                    if hasattr(line, name)
                },
                ldm=line_ldm(load),
                pallet_places=line_pallet_places(load),
                computed_volume_m3=line_volume_m3(load),
            )
            for line, load in zip(lines, loads, strict=True)
        ],
        dangerous_goods=[
            s.DangerousGoodOut(
                **{
                    name: getattr(dg, name)
                    for name in s.DangerousGoodOut.model_fields
                    if name != "line_index"
                },
                line_index=data.dangerous_goods[position]["line_index"],
            )
            for position, dg in enumerate(dgs)
        ],
        temperature=(
            s.TemperatureOut(**{n: getattr(temperature, n) for n in s.TemperatureOut.model_fields})
            if temperature
            else None
        ),
        metrics=s.Metrics.of(
            metrics,
            total_quantity(loads),
            suggest_load_type(metrics.ldm, metrics.actual_weight_kg),
        ),
        findings=[
            s.Finding(**_finding(f))
            for f in findings_for(session, order, data, today=_today(), now=_now())
        ],
        holds=[
            s.HoldOut(
                id=e.hold.id,
                hold_type=e.hold.hold_type,
                category=e.hold.category,
                reason=e.hold.reason,
                origin=e.origin,
            )
            for e in effective_holds(session, order.id, data.fields)
        ],
        payer_suggestion=s.PayerSuggestionOut(
            customer_id=suggestion.customer_id,
            customer_name=_customer_name(session, suggestion.customer_id),
            party_id=suggestion.party_id,
            party_name=_customer_name(session, suggestion.party_id),
            basis=suggestion.basis,
            source=suggestion.source,
            incoterm=suggestion.incoterm,
            side=suggestion.side,
            notes=[
                s.PayerNoteOut(warning=n.warning.value, detail=n.detail) for n in suggestion.notes
            ],
        ),
        names=_names(session, order),
        actions=_actions(current, order.department_id),
    )


def _customer_name(session: Session, customer_id: UUID | None) -> str | None:
    row = session.get(Customer, customer_id) if customer_id else None
    return row.name if row is not None else None


def _named(row: Contact | Department | None) -> s.NamedRef | None:
    if row is None:
        return None
    return s.NamedRef(id=row.id, name=row.name, archived=row.archived_at is not None)


def _customer(row: Customer | None) -> s.CustomerRef | None:
    if row is None:
        return None
    return s.CustomerRef(
        id=row.id,
        name=row.name,
        archived=row.archived_at is not None,
        po_required=row.po_required,
        customer_reference_required=row.customer_reference_required,
        own_company=row.type == CustomerType.OWN_COMPANY.value,
    )


def _place(row: Location | None) -> s.PlaceRef | None:
    if row is None:
        return None
    return s.PlaceRef(
        id=row.id,
        name=row.name,
        archived=row.archived_at is not None,
        city=row.city,
        country=row.country,
        timezone=row.timezone,
        booking_required=row.booking_required,
        requires_pickup_reference=row.requires_pickup_reference,
        requires_delivery_reference=row.requires_delivery_reference,
    )


def _names(session: Session, order: Order) -> s.OrderNames:
    """Names for the order's references, archived rows included (D72). `session.get` reads the
    identity map first, so rows already loaded for validation are not queried again."""

    def customer(customer_id: UUID | None) -> s.CustomerRef | None:
        return _customer(session.get(Customer, customer_id)) if customer_id else None

    def place(location_id: UUID | None) -> s.PlaceRef | None:
        return _place(session.get(Location, location_id)) if location_id else None

    orderer = customer(order.customer_id)
    if orderer is None:  # customer_id is NOT NULL with a RESTRICT foreign key
        raise RuntimeError(f"order {order.id} has no customer row")
    return s.OrderNames(
        customer=orderer,
        contact=_named(session.get(Contact, order.contact_id)) if order.contact_id else None,
        payer=customer(order.payer_customer_id),
        payer_party=customer(order.payer_party_customer_id),
        department=(
            _named(session.get(Department, order.department_id)) if order.department_id else None
        ),
        shipper=customer(order.shipper_customer_id),
        consignee=customer(order.consignee_customer_id),
        pickup_location=place(order.pickup_location_id),
        delivery_location=place(order.delivery_location_id),
    )


_DETAIL_COLUMNS = (
    "id",
    "order_code",
    "status",
    "source",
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
    "note_internal",
    "note_carrier",
    "note_freight_exchange",
    "pickup_instruction",
    "pickup_instruction_visibility",
    "delivery_instruction",
    "delivery_instruction_visibility",
    "delivery_notice_required",
    "quote_valid_until",
    "caused_by_order_id",
    "split_from_order_id",
    "confirmed_at",
    "confirmed_by",
    "cancel_reason",
    "reject_reason",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
)


def _locked(session: Session, order_id: UUID, expected: datetime | None = None) -> Order:
    order = lock_order(session, order_id)
    if expected is not None:
        ensure_fresh(order, expected)
    return order


def _read(session: Session, order_id: UUID) -> Order:
    order = session.get(Order, order_id, populate_existing=True)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order not found")
    return order


# --- list --------------------------------------------------------------------------------------


def _count(session: Session, query: Any) -> int:
    total = session.execute(select(func.count()).select_from(query.order_by(None).subquery()))
    return int(total.scalar_one())


@router.get("/orders", response_model=s.OrderPage)
def list_orders(
    _: ReaderDep,
    session: SessionDep,
    order_status: Annotated[list[OrderStatus] | None, Query(alias="status", max_length=12)] = None,
    customer_id: Annotated[UUID | None, Query()] = None,
    load_type: Annotated[LoadType | None, Query()] = None,
    department_id: Annotated[UUID | None, Query()] = None,
    without_department: Annotated[bool, Query()] = False,
    direction: Annotated[OrderDirection | None, Query()] = None,
    pickup_from: Annotated[date | None, Query()] = None,
    pickup_to: Annotated[date | None, Query()] = None,
    search: SearchQuery = None,
    include_closed: Annotated[bool, Query()] = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> s.OrderPage:
    """Orders with their derived totals (D130). Without a status filter, invoiced, cancelled and
    rejected orders are hidden unless `include_closed`; a delivered order shows (it waits for
    invoicing, D138). A search covers them too: the open orders come first, then the delivered
    ones, then the closed ones, and in each the best match first; `match` tells what was found
    when the row does not show it. The pickup filter reads the pickup's Earliest date. The
    direction is derived from the countries of the places (D141): an order without both places
    has none."""
    pickup = aliased(Location)
    delivery = aliased(Location)
    shipper = aliased(Customer)
    consignee = aliased(Customer)
    patterns = search_patterns(search)
    query = (
        select(Order, Customer.name, pickup, delivery, Department)
        .join(Customer, Customer.id == Order.customer_id)
        .outerjoin(pickup, pickup.id == Order.pickup_location_id)
        .outerjoin(delivery, delivery.id == Order.delivery_location_id)
        .outerjoin(Department, Department.id == Order.department_id)
    )
    if order_status:
        query = query.where(Order.status.in_([v.value for v in order_status]))
    elif not include_closed and patterns is None:
        query = query.where(Order.status.not_in([v.value for v in TERMINAL_STATES]))
    if customer_id is not None:
        query = query.where(Order.customer_id == customer_id)
    if load_type is not None:
        query = query.where(Order.load_type == load_type.value)
    if department_id is not None:
        query = query.where(Order.department_id == department_id)
    if without_department:
        query = query.where(Order.department_id.is_(None))
    if direction is not None:
        # A missing place has no country: the comparison is NULL and the order is left out.
        for place, at_home in zip((pickup, delivery), DIRECTION_ENDS[direction], strict=True):
            query = query.where(
                place.country.in_(HOME_COUNTRIES)
                if at_home
                else place.country.not_in(HOME_COUNTRIES)
            )
    if pickup_from is not None:
        query = query.where(Order.pickup_earliest_date >= pickup_from)
    if pickup_to is not None:
        query = query.where(Order.pickup_earliest_date <= pickup_to)
    if patterns is not None:
        searched = (
            Order.order_code,
            Order.customer_reference,
            Order.po_number,
            Order.pickup_reference,
            Order.delivery_reference,
            Customer.name,
            shipper.name,
            consignee.name,
        )
        closed = Order.status.in_([v.value for v in TERMINAL_STATES])
        group = case((closed, 2), (Order.status == OrderStatus.DELIVERED.value, 1), else_=0)
        query = (
            query.outerjoin(shipper, shipper.id == Order.shipper_customer_id)
            .outerjoin(consignee, consignee.id == Order.consignee_customer_id)
            .where(matches(patterns, *searched))
            .order_by(
                group,
                match_rank(patterns, *searched),
                # Among equals the earliest pickup first (a delivered order has waited the longest
                # for its invoice), but the latest one among the closed.
                case((closed, Order.pickup_earliest_date)).desc().nulls_last(),
            )
        )
    total = _count(session, query)
    if patterns is None:
        hit_field: Any = null()
    else:
        # The row shows the code and the orderer already; the names are those of `SearchHit`.
        hit_field = best_match(
            patterns,
            {
                "customer_reference": Order.customer_reference,
                "po_number": Order.po_number,
                "pickup_reference": Order.pickup_reference,
                "delivery_reference": Order.delivery_reference,
                "shipper_customer_id": shipper.name,
                "consignee_customer_id": consignee.name,
            },
            unless=(Order.order_code, Customer.name),
        )
    rows = session.execute(
        query.add_columns(
            hit_field,
            shipper.name if patterns is not None else null(),
            consignee.name if patterns is not None else null(),
        )
        .order_by(Order.pickup_earliest_date.asc().nulls_last(), Order.created_at.desc(), Order.id)
        .limit(limit)
        .offset(offset)
    ).all()
    ids = [row[0].id for row in rows]
    lines = _by_order(
        session.scalars(
            select(OrderLine).where(OrderLine.order_id.in_(ids)).order_by(OrderLine.line_no)
        )
    )
    adr = set(
        session.scalars(select(DangerousGood.order_id).where(DangerousGood.order_id.in_(ids)))
    )
    thermo = set(
        session.scalars(
            select(TemperatureRequirement.order_id).where(TemperatureRequirement.order_id.in_(ids))
        )
    )
    held = _held_orders(session, [row[0] for row in rows])
    items = []
    for row in rows:
        order, customer_name, pickup_place, delivery_place, department, *hit = row
        data = OrderData(fields={}, lines=[_line_values(line) for line in lines.get(order.id, [])])
        loads = line_loads(data)
        metrics = compute_metrics(loads)
        items.append(
            s.OrderListItem(
                id=order.id,
                order_code=order.order_code,
                status=OrderStatus(order.status),
                order_type=order.order_type,
                load_type=order.load_type,
                customer_id=order.customer_id,
                customer_name=customer_name,
                department=_named(department),
                direction=order_direction(
                    pickup_place.country if pickup_place is not None else None,
                    delivery_place.country if delivery_place is not None else None,
                ),
                customer_reference=order.customer_reference,
                po_number=order.po_number,
                pickup_reference=order.pickup_reference,
                delivery_reference=order.delivery_reference,
                pickup=_summary(pickup_place),
                pickup_window=_window(order, "pickup"),
                delivery=_summary(delivery_place),
                delivery_window=_window(order, "delivery"),
                delivery_time_type=order.delivery_time_type,
                quantity=total_quantity(loads),
                weight_kg=metrics.actual_weight_kg,
                ldm=metrics.ldm,
                chargeable_weight_kg=metrics.chargeable_weight_kg,
                has_dangerous_goods=order.id in adr,
                has_temperature=order.id in thermo,
                has_active_hold=order.id in held,
                updated_at=order.updated_at,
                match=_search_hit(order, *hit),
            )
        )
    return s.OrderPage(items=items, total=total, limit=limit, offset=offset)


def _search_hit(
    order: Order, field: str | None, shipper: str | None, consignee: str | None
) -> s.SearchHit | None:
    if field is None:
        return None
    parties = {"shipper_customer_id": shipper, "consignee_customer_id": consignee}
    value = parties[field] if field in parties else getattr(order, field)
    return s.SearchHit.model_validate({"field": field, "value": value})


def _by_order(rows: Any) -> dict[UUID, list[OrderLine]]:
    result: dict[UUID, list[OrderLine]] = {}
    for line in rows:
        result.setdefault(line.order_id, []).append(line)
    return result


def _line_values(line: OrderLine) -> dict[str, Any]:
    return {name: getattr(line, name) for name in LINE_FIELDS}


def _summary(place: Location | None) -> s.PlaceSummary:
    if place is None:
        return s.PlaceSummary(location_id=None, name=None, city=None, country=None)
    return s.PlaceSummary(
        location_id=place.id, name=place.name, city=place.city, country=place.country
    )


def _held_orders(session: Session, orders: Sequence[Order]) -> set[UUID]:
    """The orders that an active hold applies to (their own, the orderer's, the payer's or
    their trip's)."""
    if not orders:
        return set()
    ids = [o.id for o in orders]
    customers = {o.customer_id for o in orders} | {
        o.payer_customer_id for o in orders if o.payer_customer_id
    }
    trips = trips_of_orders(session, ids)
    rows = session.scalars(
        select(Hold).where(
            Hold.released_at.is_(None),
            or_(
                Hold.order_id.in_(ids),
                Hold.customer_id.in_(customers),
                Hold.trip_id.in_(set().union(*trips.values())),
            ),
        )
    ).all()
    holds = [domain_hold(r) for r in rows]
    return {
        o.id
        for o in orders
        if effective_holds_for_order(
            o.id, o.customer_id, o.payer_customer_id, holds, trips.get(o.id, set())
        )
    }


# --- one order ---------------------------------------------------------------------------------


@router.post(
    "/orders",
    response_model=s.OrderDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_RESPONSES,
)
def create(body: s.OrderIn, ctx: EditorDep, session: SessionDep) -> s.OrderDetail:
    """Save a new draft (D131); only the orderer is required."""
    with _writing(session):
        order = create_order(session, _to_data(body), changed_by=ctx.user.id, today=_today())
    return _detail(session, _read(session, order.id))


@router.post("/orders/required-fields", response_model=s.RequiredFields)
def read_required_fields(
    body: s.RequiredFieldsRequest, _: EditorDep, session: SessionDep
) -> s.RequiredFields:
    """What the confirmation requires with these choices (D149). Reads only; POST because the
    choices have rows."""
    choices = OrderChoices(
        order_type=body.order_type,
        load_type=body.load_type,
        delivery_time_type=body.delivery_time_type,
        pallet_types=[line.pallet_type for line in body.lines],
        dangerous_goods=[
            DangerousGoodChoice(dg.limited_quantity, dg.excepted_quantity)
            for dg in body.dangerous_goods
        ],
    )
    values = _plain(body.model_dump(exclude={"lines", "dangerous_goods"}))
    with _writing(session):
        return s.RequiredFields(fields=required_fields_for(session, values, choices))


@router.get("/orders/{order_id}", response_model=s.OrderDetail, responses=_RESPONSES)
def get_order(order_id: UUID, _: ReaderDep, session: SessionDep) -> s.OrderDetail:
    return _detail(session, _read(session, order_id))


@router.put("/orders/{order_id}", response_model=s.OrderDetail, responses=_RESPONSES)
def replace(
    order_id: UUID, body: s.OrderUpdate, ctx: EditorDep, session: SessionDep
) -> s.OrderDetail:
    """Replace the whole order. Lines and dangerous goods rows without an id are added, rows
    left out are removed. Saved only if `expected_updated_at` is the current version."""
    with _writing(session):
        order = _locked(session, order_id, body.expected_updated_at)
        data = _to_data(body)
        given = body.model_fields_set
        left_out = set(_KEPT_WHEN_LEFT_OUT - given)
        if "payer_source" not in given:
            left_out |= {"payer_source"} | ({"payer_customer_id"} - given)
        if not _DEPARTMENT_FIELDS & given:
            left_out |= _DEPARTMENT_FIELDS
        for name in left_out:
            del data.fields[name]
        replace_order(session, order, data, changed_by=ctx.user.id, today=_today())
    return _detail(session, _read(session, order_id))


@router.delete("/orders/{order_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_RESPONSES)
def delete(
    order_id: UUID,
    ctx: EditorDep,
    session: SessionDep,
    expected_updated_at: Annotated[datetime | None, Query()] = None,
) -> Response:
    """Delete a draft (D131); the change log keeps a deletion mark with the old values. With
    `expected_updated_at` the draft is deleted only if nobody changed it since (409 `stale`)."""
    with _writing(session):
        if expected_updated_at is not None:
            _locked(session, order_id, expected_updated_at)
        delete_order(session, order_id, changed_by=ctx.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/orders/{order_id}/confirm", response_model=s.OrderDetail, responses=_RESPONSES)
def confirm(
    order_id: UUID, body: s.ConfirmRequest, ctx: EditorDep, session: SessionDep
) -> s.OrderDetail:
    """Draft -> open with the next order code (D130, D131); blocking findings refuse it (422).
    With `shown_warnings` a warning that is not among them refuses it too (409 `new_warnings`)."""
    with _writing(session):
        order = _locked(session, order_id, body.expected_updated_at)
        confirm_order(
            session,
            order,
            changed_by=ctx.user.id,
            today=_today(),
            now=_now(),
            shown=(
                None
                if body.shown_warnings is None
                else [(w.code, w.path, w.detail) for w in body.shown_warnings]
            ),
        )
    return _detail(session, _read(session, order_id))


@router.post(
    "/orders/{order_id}/copy",
    response_model=s.OrderDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_RESPONSES,
)
def copy(
    order_id: UUID, ctx: EditorDep, session: SessionDep, body: s.CopyRequest | None = None
) -> s.OrderDetail:
    """A new draft from any order (D138): no windows, references, state or holds, except the days,
    the times and the customer's reference given here."""
    given = body or s.CopyRequest()
    with _writing(session):
        source = _read(session, order_id)
        order = copy_order(
            session,
            source,
            changed_by=ctx.user.id,
            today=_today(),
            given={
                **one_day_window("pickup", **given.pickup.model_dump()),
                **one_day_window("delivery", **given.delivery.model_dump()),
                "customer_reference": given.customer_reference,
            },
        )
    return _detail(session, _read(session, order.id))


@router.post("/orders/{order_id}/cancel", response_model=s.OrderDetail, responses=_RESPONSES)
def cancel(
    order_id: UUID, body: s.CancelRequest, ctx: EditorDep, session: SessionDep
) -> s.OrderDetail:
    """Open, routed or planned -> cancelled with a reason (D50)."""
    with _writing(session):
        order = _locked(session, order_id, body.expected_updated_at)
        cancel_order(session, order, body.reason, changed_by=ctx.user.id)
    return _detail(session, _read(session, order_id))


@router.post(
    "/orders/{order_id}/move-department", response_model=s.OrderDetail, responses=_RESPONSES
)
def move(
    order_id: UUID, body: s.MoveDepartmentRequest, ctx: EditorDep, session: SessionDep
) -> s.OrderDetail:
    """Move a confirmed order to another department with a reason, or give it its first one
    (D141). The change and the reason go to the change log."""
    with _writing(session):
        order = _locked(session, order_id, body.expected_updated_at)
        move_order_department(
            session, order, body.department_id, body.reason, changed_by=ctx.user.id
        )
    return _detail(session, _read(session, order_id))


# --- history -----------------------------------------------------------------------------------


@router.get("/orders/{order_id}/history", response_model=s.HistoryPage, responses=_RESPONSES)
def history(
    order_id: UUID,
    ctx: ReaderDep,
    session: SessionDep,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> s.HistoryPage:
    """The order's change log (D129), one group per save, newest first: the order itself and its
    lines, dangerous goods and temperature requirement, removed rows included. A viewer does not
    get the email address of who made a change (D150)."""
    _read(session, order_id)
    visible = may_see_contact_details(Role(ctx.user.role))
    order_key = str(order_id)
    child_ids = set(
        session.scalars(
            select(AuditLog.entity_id).where(
                AuditLog.entity_type.in_(_CHILD_TYPES),
                or_(
                    AuditLog.new_value["order_id"].astext == order_key,
                    AuditLog.old_value["order_id"].astext == order_key,
                ),
            )
        )
    )
    for table in (OrderLine, DangerousGood, TemperatureRequirement):
        child_ids |= set(session.scalars(select(table.id).where(table.order_id == order_id)))
    belongs = or_(
        and_(AuditLog.entity_type == AuditEntityType.ORDER.value, AuditLog.entity_id == order_id),
        and_(AuditLog.entity_type.in_(_CHILD_TYPES), AuditLog.entity_id.in_(child_ids)),
    )
    groups = (
        select(AuditLog.request_id, func.max(AuditLog.changed_at).label("at"))
        .where(belongs)
        .group_by(AuditLog.request_id)
    )
    total = _count(session, groups)
    page = session.execute(
        groups.order_by(func.max(AuditLog.changed_at).desc(), AuditLog.request_id)
        .limit(limit)
        .offset(offset)
    ).all()
    request_ids = [row.request_id for row in page]
    rows = session.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.changed_by)
        .where(belongs, AuditLog.request_id.in_(request_ids))
        .order_by(AuditLog.id)
    ).all()
    grouped: dict[UUID, s.HistoryGroup | None] = dict.fromkeys(request_ids)
    for entry, email in rows:
        group = grouped.get(entry.request_id)
        if group is None:
            group = s.HistoryGroup(
                request_id=entry.request_id,
                changed_at=entry.changed_at,
                changed_by=entry.changed_by,
                changed_by_email=email if visible else None,
                changed_by_visible=visible or entry.changed_by is None,
                entries=[],
            )
            grouped[entry.request_id] = group
        group.entries.append(
            s.HistoryEntry(
                entity_type=entry.entity_type,
                entity_id=entry.entity_id,
                action=entry.action,
                field=entry.field,
                old_value=entry.old_value,
                new_value=entry.new_value,
                reason=entry.reason,
            )
        )
    return s.HistoryPage(
        names=_history_names(session, [entry for entry, _ in rows]),
        items=[g for g in grouped.values() if g is not None],
        total=total,
        limit=limit,
        offset=offset,
    )


def _history_names(session: Session, entries: Sequence[AuditLog]) -> dict[str, str]:
    """The names of the departments, customers and contacts the entries point to: a former one is
    not among the order's own names (D141, D142)."""
    names: dict[str, str] = {}
    for model, fields in (
        (Department, frozenset({DEPARTMENT_FIELD})),
        (Customer, _HISTORY_CUSTOMER_FIELDS),
        (Contact, frozenset({"contact_id"})),
    ):
        ids = {
            UUID(value)
            for entry in entries
            if entry.field in fields
            for value in (entry.old_value, entry.new_value)
            if value is not None
        }
        if ids:
            rows = session.execute(select(model.id, model.name).where(model.id.in_(ids)))
            names |= {str(row.id): row.name for row in rows}
    return names


_HISTORY_CUSTOMER_FIELDS = frozenset(
    {
        "customer_id",
        "shipper_customer_id",
        "consignee_customer_id",
        "payer_customer_id",
        "payer_party_customer_id",
    }
)
