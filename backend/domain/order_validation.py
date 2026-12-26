"""Order validation: blocking and warning findings with stable codes (D130, D135). Pure domain
module.

The system checks and suggests; the dispatcher decides (rule 8). Every finding has a stable
`FindingCode`, a severity and a path to the field, and no text: the frontend translates the code
(D34), so there is one validation logic and it lives here.

Two levels:

- `validate_for_save`: structural contradictions. They mirror every database CHECK constraint
  that the input values can break (Latest before Earliest, FIX and Termin structure, load type on
  a non-goods order, blank texts, the declared value, line values, a dangerous goods row's shape,
  a temperature range), so that the database never has to refuse a save with an
  IntegrityError, and add the one rule the database cannot hold: a clock time that does not
  exist at the location because of the daylight saving change (D80). An incomplete draft passes:
  missing values are not contradictions. The constraints that follow the state (order code,
  confirmation time, reasons) belong to the state machine and the confirmation.
- `validate_for_confirmation`: the save findings, the required information (D130) and the
  warnings. Blocking findings stop the confirmation (draft/quote/received -> open); warnings do
  not.

Blocking at confirmation: a missing required value, delivery before pickup (each window in its
own place's time zone), a dangerous goods line without its required data, and ADR class 1, which
is not carried (D110). Warnings: the lines exceed the load type (suggest changing it, D40), a
place that needs an appointment (D120), time, temperature, reference or email written in free
text (T25), odour-spreading goods (D110), the same customer and reference already open, an
active hold of the customer or the order (D117), an expired quote, a payer suggestion that needs
checking (D136: fallback to the orderer, Incoterms leg), a dangerous goods line without packing
group (not for the classes that have none, ADR 2.1.1.3) or tunnel code, and dangerous goods on
a food order (D110, D136), a pickup whose last day has passed at the pickup place before the
order is confirmed (D138), and a loading reference the pickup place asks for or a reference
the customer asks for is missing (D138).

D143 (goods orders): every line needs a weight, a description, a package type or a pallet type
(the pallet type OTHER says nothing of the package, so it needs the package type) and a size: LDM
or volume, declared or computed. A PTL or LTL line needs its quantity; on an FTL a missing one is a
warning. Further warnings: a declared LDM that differs clearly from the computed one
(`load_metrics.ldm_deviation`), and a missing shipper or consignee. D141: every order needs a
department, and `no_departments` says that there is none to choose. An order confirmed before
these rules shows the findings, but they do not stop other changes (`db/orders.py`).
"""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from domain.free_text_hints import HintKind, scan_free_text
from domain.holds import EffectiveHold, HoldOrigin
from domain.load_metrics import (
    LineLoad,
    LoadFactors,
    LoadTypeLimits,
    compute_metrics,
    ldm_deviation,
    line_ldm,
    line_volume_m3,
    non_positive_fields,
    suggest_load_type,
)
from domain.order_states import PRE_ORDER_STATES, OrderStatus
from domain.orders import (
    CURRENCY_PATTERN,
    TRANSPORT_CATEGORIES,
    DangerousQuantityUnit,
    GoodsCategory,
    LoadType,
    OrderType,
    PackageType,
    PackingGroup,
    PalletType,
    is_package_type,
    is_valid_adr_class,
    is_valid_un_number,
)
from domain.payer import PayerNote, PayerWarning
from domain.time_types import (
    DeliveryTimeProblem,
    TimeBound,
    TimeType,
    TimeWindow,
    delivery_precedes_pickup,
    delivery_time_problem,
    skipped_clock_times,
)


class Severity(StrEnum):
    BLOCKING = "blocking"
    WARNING = "warning"


class FindingCode(StrEnum):
    # --- structure (save)
    PICKUP_LATEST_BEFORE_EARLIEST = "pickup_latest_before_earliest"
    DELIVERY_LATEST_BEFORE_EARLIEST = "delivery_latest_before_earliest"
    FIX_DAYS_DIFFER = "fix_days_differ"
    FIX_CLOCK_TIME_MISMATCH = "fix_clock_time_mismatch"
    TERMIN_NEEDS_CLOCK_TIME = "termin_needs_clock_time"
    PICKUP_TIME_SKIPPED_BY_DST = "pickup_time_skipped_by_dst"
    DELIVERY_TIME_SKIPPED_BY_DST = "delivery_time_skipped_by_dst"
    TEMPERATURE_EMPTY = "temperature_empty"
    TEMPERATURE_MIN_ABOVE_MAX = "temperature_min_above_max"
    TEMPERATURE_SETPOINT_OUTSIDE_RANGE = "temperature_setpoint_outside_range"
    DG_UN_INVALID = "dg_un_invalid"
    DG_CLASS_INVALID = "dg_class_invalid"
    DG_PACKING_GROUP_INVALID = "dg_packing_group_invalid"
    DG_CATEGORY_INVALID = "dg_category_invalid"
    DG_QUANTITY_NOT_POSITIVE = "dg_quantity_not_positive"
    DG_PACKAGES_NOT_POSITIVE = "dg_packages_not_positive"
    DG_LIMITED_AND_EXCEPTED = "dg_limited_and_excepted"
    DG_UNIT_INVALID = "dg_unit_invalid"
    DG_SUBSIDIARY_HAZARD_INVALID = "dg_subsidiary_hazard_invalid"
    TEMPERATURE_TOLERANCE_NEGATIVE = "temperature_tolerance_negative"
    LOAD_TYPE_NOT_ALLOWED = "load_type_not_allowed"
    ORDER_REFERENCES_ITSELF = "order_references_itself"
    # A text that is given but empty or only spaces (path names the field).
    TEXT_BLANK = "text_blank"
    # A line value that is given but not positive (path names the field).
    LINE_VALUE_NOT_POSITIVE = "line_value_not_positive"
    DECLARED_VALUE_CURRENCY_INVALID = "declared_value_currency_invalid"
    DECLARED_VALUE_NEGATIVE = "declared_value_negative"
    DECLARED_VALUE_INCOMPLETE = "declared_value_incomplete"
    # D140: an Incoterm place without an Incoterm code.
    INCOTERM_PLACE_WITHOUT_CODE = "incoterm_place_without_code"
    # D139: a minimum internal height that is given but not positive.
    MIN_INTERNAL_HEIGHT_NOT_POSITIVE = "min_internal_height_not_positive"
    # D149: a new package type that is not on the list; an old free text may stay.
    PACKAGE_TYPE_UNKNOWN = "package_type_unknown"
    # --- required at confirmation
    MISSING_LOAD_TYPE = "missing_load_type"
    MISSING_PICKUP_LOCATION = "missing_pickup_location"
    MISSING_PICKUP_EARLIEST = "missing_pickup_earliest"
    MISSING_PICKUP_LATEST = "missing_pickup_latest"
    MISSING_DELIVERY_LOCATION = "missing_delivery_location"
    MISSING_DELIVERY_EARLIEST = "missing_delivery_earliest"
    MISSING_DELIVERY_LATEST = "missing_delivery_latest"
    MISSING_DELIVERY_TIME_TYPE = "missing_delivery_time_type"
    NO_GOODS_LINES = "no_goods_lines"
    MISSING_PAYER = "missing_payer"
    MISSING_PO_NUMBER = "missing_po_number"
    DELIVERY_BEFORE_PICKUP = "delivery_before_pickup"
    # D141: no department on the order; or no active department exists to choose.
    MISSING_DEPARTMENT = "missing_department"
    NO_DEPARTMENTS = "no_departments"
    # D148: the department of an unconfirmed order has been archived: choose another one.
    ARCHIVED_DEPARTMENT = "archived_department"
    # D143: what each goods line needs.
    MISSING_LINE_WEIGHT = "missing_line_weight"
    MISSING_LINE_DESCRIPTION = "missing_line_description"
    MISSING_LINE_PACKAGE = "missing_line_package"
    MISSING_LINE_SIZE = "missing_line_size"
    MISSING_LINE_QUANTITY = "missing_line_quantity"
    DG_UN_MISSING = "dg_un_missing"
    DG_NAME_MISSING = "dg_name_missing"
    DG_CLASS_MISSING = "dg_class_missing"
    DG_PACKAGES_MISSING = "dg_packages_missing"
    DG_QUANTITY_MISSING = "dg_quantity_missing"
    DG_CATEGORY_MISSING = "dg_category_missing"
    DG_CLASS_1_NOT_CARRIED = "dg_class_1_not_carried"
    # --- warnings
    LOAD_EXCEEDS_LOAD_TYPE = "load_exceeds_load_type"
    # D138: the pickup window's last day is over at the pickup place, before the confirmation.
    PICKUP_IN_PAST = "pickup_in_past"
    PICKUP_BOOKING_REQUIRED = "pickup_booking_required"
    DELIVERY_BOOKING_REQUIRED = "delivery_booking_required"
    FREE_TEXT_TEMPERATURE = "free_text_temperature"
    FREE_TEXT_APPOINTMENT = "free_text_appointment"
    FREE_TEXT_REFERENCE = "free_text_reference"
    FREE_TEXT_PICKUP_REFERENCE = "free_text_pickup_reference"
    FREE_TEXT_DELIVERY_REFERENCE = "free_text_delivery_reference"
    FREE_TEXT_EMAIL = "free_text_email"
    ODOUR_EMITTING_GOODS = "odour_emitting_goods"
    DUPLICATE_OPEN_ORDER = "duplicate_open_order"
    CUSTOMER_HOLD_ACTIVE = "customer_hold_active"
    ORDER_HOLD_ACTIVE = "order_hold_active"
    QUOTE_EXPIRED = "quote_expired"
    DG_PACKING_GROUP_MISSING = "dg_packing_group_missing"
    DG_TUNNEL_CODE_MISSING = "dg_tunnel_code_missing"
    ADR_WITH_FOOD = "adr_with_food"
    # D140: the orderer is neither the shipper nor the consignee (check the payer), or nothing is
    # suggested because the Incoterm's party is not on the order (choose the payer by hand).
    PAYER_ORDERER_CHECK = "payer_orderer_check"
    PAYER_MANUAL_REQUIRED = "payer_manual_required"
    # D140 (21.12.2026): the payer, suggested or chosen by hand, is archived. A credit hold is
    # not repeated here: it shows as `customer_hold_active` with its role.
    PAYER_CUSTOMER_INACTIVE = "payer_customer_inactive"
    PICKUP_REFERENCE_MISSING = "pickup_reference_missing"
    CUSTOMER_REFERENCE_MISSING = "customer_reference_missing"
    # D143: an FTL line without a quantity; a declared LDM far from the computed one (detail
    # `<declared>:<computed>`); a party missing from a goods order.
    FTL_LINE_QUANTITY_MISSING = "ftl_line_quantity_missing"
    LINE_LDM_DEVIATES = "line_ldm_deviates"
    # D143: only the volume is known, so the line is missing from the LDM total.
    LINE_LDM_MISSING = "line_ldm_missing"
    # D143: neither the pallet type nor the package type says what the goods are packed in.
    LINE_PACKAGE_UNSPECIFIC = "line_package_unspecific"
    SHIPPER_MISSING = "shipper_missing"
    CONSIGNEE_MISSING = "consignee_missing"


_WARNINGS = frozenset(
    {
        FindingCode.LOAD_EXCEEDS_LOAD_TYPE,
        FindingCode.PICKUP_IN_PAST,
        FindingCode.PICKUP_BOOKING_REQUIRED,
        FindingCode.DELIVERY_BOOKING_REQUIRED,
        FindingCode.FREE_TEXT_TEMPERATURE,
        FindingCode.FREE_TEXT_APPOINTMENT,
        FindingCode.FREE_TEXT_REFERENCE,
        FindingCode.FREE_TEXT_PICKUP_REFERENCE,
        FindingCode.FREE_TEXT_DELIVERY_REFERENCE,
        FindingCode.FREE_TEXT_EMAIL,
        FindingCode.ODOUR_EMITTING_GOODS,
        FindingCode.DUPLICATE_OPEN_ORDER,
        FindingCode.CUSTOMER_HOLD_ACTIVE,
        FindingCode.ORDER_HOLD_ACTIVE,
        FindingCode.QUOTE_EXPIRED,
        FindingCode.DG_PACKING_GROUP_MISSING,
        FindingCode.DG_TUNNEL_CODE_MISSING,
        FindingCode.ADR_WITH_FOOD,
        FindingCode.PAYER_ORDERER_CHECK,
        FindingCode.PAYER_MANUAL_REQUIRED,
        FindingCode.PAYER_CUSTOMER_INACTIVE,
        FindingCode.PICKUP_REFERENCE_MISSING,
        FindingCode.CUSTOMER_REFERENCE_MISSING,
        FindingCode.FTL_LINE_QUANTITY_MISSING,
        FindingCode.LINE_LDM_DEVIATES,
        FindingCode.LINE_LDM_MISSING,
        FindingCode.LINE_PACKAGE_UNSPECIFIC,
        FindingCode.SHIPPER_MISSING,
        FindingCode.CONSIGNEE_MISSING,
    }
)

SEVERITY: dict[FindingCode, Severity] = {
    code: Severity.WARNING if code in _WARNINGS else Severity.BLOCKING for code in FindingCode
}


@dataclass(frozen=True)
class Finding:
    code: FindingCode
    # Path to the field or row, e.g. `delivery`, `lines[0]` or `dangerous_goods[1].un_number`.
    path: str | None = None
    # Extra value for the message, e.g. the suggested load type.
    detail: str | None = None

    @property
    def severity(self) -> Severity:
        return SEVERITY[self.code]


@dataclass(frozen=True)
class Place:
    """What validation needs to know about a pickup or delivery place."""

    selected: bool = False
    timezone: ZoneInfo | None = None
    # `locations.booking_required` (D120).
    booking_required: bool = False
    # `locations.requires_pickup_reference` or `requires_delivery_reference`, by the place's role
    # on the order (D138).
    reference_required: bool = False


@dataclass(frozen=True)
class Window:
    """Earliest and Latest as entered; either may be missing in a draft."""

    earliest: TimeBound | None = None
    latest: TimeBound | None = None

    def complete(self) -> TimeWindow | None:
        """The window as a `TimeWindow`, or None when a bound is missing or Latest < Earliest."""
        if self.earliest is None or self.latest is None:
            return None
        try:
            return TimeWindow(self.earliest, self.latest)
        except ValueError:
            return None

    def inverted(self) -> bool:
        return (
            self.earliest is not None
            and self.latest is not None
            and self.latest.sort_key(end_of_day=True) < self.earliest.sort_key(end_of_day=False)
        )


@dataclass(frozen=True)
class LineInput:
    load: LineLoad = field(default_factory=LineLoad)
    description: str | None = None
    package_type: str | None = None
    inner_quantity: int | None = None
    inner_package_type: str | None = None
    odour_emitting: bool = False
    odour_sensitive: bool = False


@dataclass(frozen=True)
class DangerousGoodInput:
    un_number: str | None = None
    proper_shipping_name: str | None = None
    hazard_class: str | None = None
    packing_group: str | None = None
    package_count: int | None = None
    package_type: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    transport_category: int | None = None
    tunnel_code: str | None = None
    subsidiary_hazards: Sequence[str] = ()
    limited_quantity: bool = False
    excepted_quantity: bool = False


@dataclass(frozen=True)
class TemperatureInput:
    setpoint_c: Decimal | None = None
    min_c: Decimal | None = None
    max_c: Decimal | None = None
    tolerance_min: int | None = None


@dataclass(frozen=True)
class OrderInput:
    """The order as validation reads it: plain values, no database rows."""

    status: OrderStatus = OrderStatus.DRAFT
    order_type: OrderType = OrderType.GOODS
    load_type: LoadType | None = None
    pickup_place: Place = field(default_factory=Place)
    delivery_place: Place = field(default_factory=Place)
    pickup: Window = field(default_factory=Window)
    delivery: Window = field(default_factory=Window)
    delivery_time_type: TimeType | None = None
    payer_set: bool = False
    # D141: whether the order has a department, and whether any active one exists.
    department_set: bool = False
    departments_exist: bool = True
    department_archived: bool = False
    # D143: the parties of a goods order.
    shipper_set: bool = False
    consignee_set: bool = False
    po_number: str | None = None
    # `customers.po_required` and `customer_reference_required` of the payer, or of the ordering
    # customer while there is no payer (D138: the requirement is the invoice approver's).
    customer_po_required: bool = False
    customer_reference: str | None = None
    customer_reference_required: bool = False
    pickup_reference: str | None = None
    delivery_reference: str | None = None
    # D140: the delivery term; its place only with a code.
    incoterm_code: str | None = None
    incoterm_place: str | None = None
    goods_category: GoodsCategory | None = None
    # The order's own id (None for a new order) and the orders it points at.
    order_id: uuid.UUID | None = None
    caused_by_order_id: uuid.UUID | None = None
    copied_from_order_id: uuid.UUID | None = None
    split_from_order_id: uuid.UUID | None = None
    declared_value_cents: int | None = None
    declared_value_currency: str | None = None
    # D139: metres; the load unit is checked against it only on a trip (2C-2 / phase 5).
    min_internal_height_m: Decimal | None = None
    lines: Sequence[LineInput] = ()
    dangerous_goods: Sequence[DangerousGoodInput] = ()
    temperature: TemperatureInput | None = None
    # Free text fields by path (notes, instructions, line descriptions) for the T25 hints.
    texts: Mapping[str, str | None] = field(default_factory=dict)
    quote_valid_until: date | None = None
    # Another open order of the same customer with the same reference (looked up by the service).
    duplicate_open_order: bool = False
    holds: Sequence[EffectiveHold] = ()
    # The notes of the payer suggestion (`PayerSuggestion.notes`), given only while the stored
    # payer follows the suggestion (not manual): a manually chosen payer needs no warning (D140).
    payer_notes: Sequence[PayerNote] = ()
    # The stored payer's customer card is archived, a manual payer's too (D140, 21.12.2026).
    payer_archived: bool = False
    # The payer, to name a customer's hold by its role: the payer's role wins when the orderer
    # pays as well, since the credit risk is the payer's (D140).
    payer_customer_id: uuid.UUID | None = None


def has_blocking(findings: Sequence[Finding]) -> bool:
    return any(f.severity is Severity.BLOCKING for f in findings)


def blocking_findings(findings: Sequence[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity is Severity.BLOCKING]


def warning_findings(findings: Sequence[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity is Severity.WARNING]


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _given_but_blank(value: str | None) -> bool:
    """A text that is present but has no content: what the not-blank CHECKs refuse."""
    return value is not None and not value.strip()


# ADR 2.1.1.3: these classes have no packing groups, so a missing one is no omission (D136).
CLASSES_WITHOUT_PACKING_GROUP = frozenset({"2", "5.2", "6.2", "7"})
# ADR 2.1.1.3 also leaves out the self-reactive substances of Class 4.1: the generic entries
# UN 3221-3240 (self-reactive liquid or solid, types B-F, with and without temperature control).
SELF_REACTIVE_UN_NUMBERS = frozenset(str(number) for number in range(3221, 3241))
# Goods that ADR 7.5.4 and D110 keep apart from dangerous goods: food, feed and medicine (D136).
CARE_GOODS = frozenset({GoodsCategory.FOOD, GoodsCategory.FEED, GoodsCategory.MEDICINE})


def needs_packing_group(hazard_class: str | None, un_number: str | None) -> bool:
    """Whether ADR 2.1.1.3 assigns a packing group to the substance on the row."""
    if hazard_class in CLASSES_WITHOUT_PACKING_GROUP:
        return False
    return not (hazard_class == "4.1" and un_number in SELF_REACTIVE_UN_NUMBERS)


def new_warnings(
    findings: Iterable[Finding], shown: Iterable[tuple[str, str | None, str | None]]
) -> list[Finding]:
    """The warnings the user has not seen (D138): a confirmation accepts only the shown ones. The
    detail counts too: a warning whose figure has changed is a new one."""
    seen = set(shown)
    return [
        f
        for f in findings
        if f.severity is Severity.WARNING and (f.code.value, f.path, f.detail) not in seen
    ]


# --- save: structure -------------------------------------------------------------------------


def _window_findings(
    prefix: str,
    window: Window,
    place: Place,
    inverted: FindingCode,
    skipped: FindingCode,
) -> list[Finding]:
    findings = []
    if window.inverted():
        findings.append(Finding(inverted, prefix))
    if place.timezone is not None and any(
        skipped_clock_times(TimeWindow(bound, bound), place.timezone)
        for bound in (window.earliest, window.latest)
        if bound is not None
    ):
        findings.append(Finding(skipped, prefix))
    return findings


_PROBLEM_CODES = {
    DeliveryTimeProblem.FIX_DAYS_DIFFER: FindingCode.FIX_DAYS_DIFFER,
    DeliveryTimeProblem.FIX_CLOCK_TIME_MISMATCH: FindingCode.FIX_CLOCK_TIME_MISMATCH,
    DeliveryTimeProblem.TERMIN_NEEDS_CLOCK_TIME: FindingCode.TERMIN_NEEDS_CLOCK_TIME,
}


def _temperature_findings(temperature: TemperatureInput) -> list[Finding]:
    path = "temperature"
    given = [
        v for v in (temperature.setpoint_c, temperature.min_c, temperature.max_c) if v is not None
    ]
    if not given:
        return [Finding(FindingCode.TEMPERATURE_EMPTY, path)]
    findings = []
    low, high, setpoint = temperature.min_c, temperature.max_c, temperature.setpoint_c
    if low is not None and high is not None and low > high:
        findings.append(Finding(FindingCode.TEMPERATURE_MIN_ABOVE_MAX, path))
    if setpoint is not None and (
        (low is not None and setpoint < low) or (high is not None and setpoint > high)
    ):
        findings.append(Finding(FindingCode.TEMPERATURE_SETPOINT_OUTSIDE_RANGE, path))
    if temperature.tolerance_min is not None and temperature.tolerance_min < 0:
        findings.append(Finding(FindingCode.TEMPERATURE_TOLERANCE_NEGATIVE, path))
    return findings


def _dg_shape_findings(index: int, dg: DangerousGoodInput) -> list[Finding]:
    base = f"dangerous_goods[{index}]"
    findings = []
    if dg.un_number is not None and not is_valid_un_number(dg.un_number):
        findings.append(Finding(FindingCode.DG_UN_INVALID, f"{base}.un_number"))
    if dg.hazard_class is not None and not is_valid_adr_class(dg.hazard_class):
        findings.append(Finding(FindingCode.DG_CLASS_INVALID, f"{base}.hazard_class"))
    if dg.packing_group is not None and dg.packing_group not in {g.value for g in PackingGroup}:
        findings.append(Finding(FindingCode.DG_PACKING_GROUP_INVALID, f"{base}.packing_group"))
    if dg.transport_category is not None and dg.transport_category not in TRANSPORT_CATEGORIES:
        findings.append(Finding(FindingCode.DG_CATEGORY_INVALID, f"{base}.transport_category"))
    if dg.quantity is not None and dg.quantity <= 0:
        findings.append(Finding(FindingCode.DG_QUANTITY_NOT_POSITIVE, f"{base}.quantity"))
    if dg.package_count is not None and dg.package_count <= 0:
        findings.append(Finding(FindingCode.DG_PACKAGES_NOT_POSITIVE, f"{base}.package_count"))
    if dg.limited_quantity and dg.excepted_quantity:
        findings.append(Finding(FindingCode.DG_LIMITED_AND_EXCEPTED, base))
    if dg.quantity_unit is not None and dg.quantity_unit not in {
        u.value for u in DangerousQuantityUnit
    }:
        findings.append(Finding(FindingCode.DG_UNIT_INVALID, f"{base}.quantity_unit"))
    for hazard in dg.subsidiary_hazards:
        if not is_valid_adr_class(hazard):
            findings.append(
                Finding(
                    FindingCode.DG_SUBSIDIARY_HAZARD_INVALID, f"{base}.subsidiary_hazards", hazard
                )
            )
    for name in ("proper_shipping_name", "package_type", "tunnel_code"):
        if _given_but_blank(getattr(dg, name)):
            findings.append(Finding(FindingCode.TEXT_BLANK, f"{base}.{name}"))
    return findings


def _line_findings(index: int, line: LineInput) -> list[Finding]:
    base = f"lines[{index}]"
    findings = [
        Finding(FindingCode.LINE_VALUE_NOT_POSITIVE, f"{base}.{name}")
        for name in non_positive_fields(line.load)
    ]
    if line.inner_quantity is not None and line.inner_quantity <= 0:
        findings.append(Finding(FindingCode.LINE_VALUE_NOT_POSITIVE, f"{base}.inner_quantity"))
    for name in ("description", "package_type", "inner_package_type"):
        if _given_but_blank(getattr(line, name)):
            findings.append(Finding(FindingCode.TEXT_BLANK, f"{base}.{name}"))
    return findings


def _order_field_findings(order: OrderInput) -> list[Finding]:
    findings = []
    if order.load_type is not None and order.order_type is not OrderType.GOODS:
        findings.append(Finding(FindingCode.LOAD_TYPE_NOT_ALLOWED, "load_type"))
    for name in (
        "customer_reference",
        "po_number",
        "pickup_reference",
        "delivery_reference",
        "incoterm_place",
    ):
        if _given_but_blank(getattr(order, name)):
            findings.append(Finding(FindingCode.TEXT_BLANK, name))
    if order.incoterm_place is not None and order.incoterm_code is None:
        findings.append(Finding(FindingCode.INCOTERM_PLACE_WITHOUT_CODE, "incoterm_place"))
    if order.order_id is not None:
        for name in ("caused_by_order_id", "copied_from_order_id", "split_from_order_id"):
            if getattr(order, name) == order.order_id:
                findings.append(Finding(FindingCode.ORDER_REFERENCES_ITSELF, name))
    currency, cents = order.declared_value_currency, order.declared_value_cents
    if currency is not None and re.fullmatch(CURRENCY_PATTERN, currency) is None:
        findings.append(
            Finding(FindingCode.DECLARED_VALUE_CURRENCY_INVALID, "declared_value_currency")
        )
    if cents is not None and cents < 0:
        findings.append(Finding(FindingCode.DECLARED_VALUE_NEGATIVE, "declared_value_cents"))
    if (cents is None) != (currency is None):
        findings.append(Finding(FindingCode.DECLARED_VALUE_INCOMPLETE, "declared_value_cents"))
    if order.min_internal_height_m is not None and order.min_internal_height_m <= 0:
        findings.append(
            Finding(FindingCode.MIN_INTERNAL_HEIGHT_NOT_POSITIVE, "min_internal_height_m")
        )
    return findings


def validate_for_save(order: OrderInput) -> list[Finding]:
    """Contradictions that stop even a draft from being saved. Incomplete is not contradictory."""
    findings = _window_findings(
        "pickup",
        order.pickup,
        order.pickup_place,
        FindingCode.PICKUP_LATEST_BEFORE_EARLIEST,
        FindingCode.PICKUP_TIME_SKIPPED_BY_DST,
    )
    findings += _window_findings(
        "delivery",
        order.delivery,
        order.delivery_place,
        FindingCode.DELIVERY_LATEST_BEFORE_EARLIEST,
        FindingCode.DELIVERY_TIME_SKIPPED_BY_DST,
    )
    if (
        order.delivery_time_type is not None
        and order.delivery.earliest is not None
        and order.delivery.latest is not None
    ):
        problem = delivery_time_problem(
            order.delivery_time_type, order.delivery.earliest, order.delivery.latest
        )
        if problem is not None:
            findings.append(Finding(_PROBLEM_CODES[problem], "delivery"))
    if order.temperature is not None:
        findings += _temperature_findings(order.temperature)
    findings += _order_field_findings(order)
    for index, line in enumerate(order.lines):
        findings += _line_findings(index, line)
    for index, dg in enumerate(order.dangerous_goods):
        findings += _dg_shape_findings(index, dg)
    return findings


def new_package_type_findings(
    index: int, new: Mapping[str, object], stored: Mapping[str, object] | None
) -> list[Finding]:
    """D149: a package type is chosen from the list, unless the line had the same text already.

    Not a part of `validate_for_save`: an old text is no contradiction and never stops a save or
    a confirmation."""
    findings = []
    for name in ("package_type", "inner_package_type"):
        value = new.get(name)
        if not isinstance(value, str) or not value.strip() or is_package_type(value):
            continue
        if stored is None or stored.get(name) != value:
            findings.append(Finding(FindingCode.PACKAGE_TYPE_UNKNOWN, f"lines[{index}].{name}"))
    return findings


# --- confirmation: required information ------------------------------------------------------


def _window_required(
    prefix: str, window: Window, place: Place, codes: tuple[FindingCode, FindingCode, FindingCode]
) -> list[Finding]:
    location, earliest, latest = codes
    findings = []
    if not place.selected:
        findings.append(Finding(location, prefix))
    if window.earliest is None:
        findings.append(Finding(earliest, f"{prefix}.earliest"))
    if window.latest is None:
        findings.append(Finding(latest, f"{prefix}.latest"))
    return findings


def _dg_required_findings(index: int, dg: DangerousGoodInput) -> list[Finding]:
    base = f"dangerous_goods[{index}]"
    findings = []
    if _blank(dg.un_number):
        findings.append(Finding(FindingCode.DG_UN_MISSING, f"{base}.un_number"))
    if _blank(dg.proper_shipping_name):
        findings.append(Finding(FindingCode.DG_NAME_MISSING, f"{base}.proper_shipping_name"))
    if _blank(dg.hazard_class):
        findings.append(Finding(FindingCode.DG_CLASS_MISSING, f"{base}.hazard_class"))
    elif dg.hazard_class == "1":
        # D110: explosives are not carried.
        findings.append(Finding(FindingCode.DG_CLASS_1_NOT_CARRIED, f"{base}.hazard_class"))
    if dg.package_count is None or _blank(dg.package_type):
        findings.append(Finding(FindingCode.DG_PACKAGES_MISSING, base))
    if dg.quantity is None or _blank(dg.quantity_unit):
        findings.append(Finding(FindingCode.DG_QUANTITY_MISSING, base))
    exempt = dg.limited_quantity or dg.excepted_quantity
    if dg.transport_category is None and not exempt:
        findings.append(Finding(FindingCode.DG_CATEGORY_MISSING, f"{base}.transport_category"))
    if dg.packing_group is None and needs_packing_group(dg.hazard_class, dg.un_number):
        findings.append(Finding(FindingCode.DG_PACKING_GROUP_MISSING, f"{base}.packing_group"))
    if _blank(dg.tunnel_code):
        findings.append(Finding(FindingCode.DG_TUNNEL_CODE_MISSING, f"{base}.tunnel_code"))
    return findings


def _line_required_findings(
    index: int, line: LineInput, load_type: LoadType | None
) -> list[Finding]:
    """What a goods line needs to be confirmed (D143), and its warnings."""
    base = f"lines[{index}]"
    load = line.load
    findings = []
    if load.weight_kg is None:
        findings.append(Finding(FindingCode.MISSING_LINE_WEIGHT, f"{base}.weight_kg"))
    if _blank(line.description):
        findings.append(Finding(FindingCode.MISSING_LINE_DESCRIPTION, f"{base}.description"))
    if _blank(line.package_type) and load.pallet_type in (None, PalletType.OTHER):
        findings.append(Finding(FindingCode.MISSING_LINE_PACKAGE, f"{base}.package_type"))
    if line.package_type == PackageType.OTHER and load.pallet_type is PalletType.OTHER:
        findings.append(Finding(FindingCode.LINE_PACKAGE_UNSPECIFIC, f"{base}.package_type"))
    if line_ldm(load) is None:
        if line_volume_m3(load) is None:
            findings.append(Finding(FindingCode.MISSING_LINE_SIZE, base))
        else:
            findings.append(Finding(FindingCode.LINE_LDM_MISSING, f"{base}.declared_ldm"))
    if load.quantity is None and load_type is not None:
        code = (
            FindingCode.FTL_LINE_QUANTITY_MISSING
            if load_type is LoadType.FTL
            else FindingCode.MISSING_LINE_QUANTITY
        )
        findings.append(Finding(code, f"{base}.quantity"))
    deviation = ldm_deviation(load, load_type)
    if deviation is not None:
        declared, computed = deviation
        findings.append(
            Finding(FindingCode.LINE_LDM_DEVIATES, f"{base}.declared_ldm", f"{declared}:{computed}")
        )
    return findings


_LOAD_TYPE_RANK = {LoadType.LTL: 0, LoadType.PTL: 1, LoadType.FTL: 2}


def _free_text_findings(order: OrderInput) -> list[Finding]:
    """T25: one warning per kind, at the first field that has the hint. A hint is quiet when
    its field is filled: a generic reference by the customer reference or the PO number, a
    loading or unloading reference only by its own field (D138)."""
    findings: list[Finding] = []
    seen: set[HintKind] = set()
    filled = {
        HintKind.TEMPERATURE: order.temperature is not None,
        HintKind.REFERENCE: not _blank(order.customer_reference) or not _blank(order.po_number),
        HintKind.PICKUP_REFERENCE: not _blank(order.pickup_reference),
        HintKind.DELIVERY_REFERENCE: not _blank(order.delivery_reference),
    }
    for path, text in order.texts.items():
        for hint in scan_free_text(text):
            if hint.kind in seen or filled.get(hint.kind, False):
                continue
            seen.add(hint.kind)
            code = {
                HintKind.TEMPERATURE: FindingCode.FREE_TEXT_TEMPERATURE,
                HintKind.APPOINTMENT: FindingCode.FREE_TEXT_APPOINTMENT,
                HintKind.REFERENCE: FindingCode.FREE_TEXT_REFERENCE,
                HintKind.PICKUP_REFERENCE: FindingCode.FREE_TEXT_PICKUP_REFERENCE,
                HintKind.DELIVERY_REFERENCE: FindingCode.FREE_TEXT_DELIVERY_REFERENCE,
                HintKind.EMAIL: FindingCode.FREE_TEXT_EMAIL,
            }[hint.kind]
            findings.append(Finding(code, path, hint.excerpt))
    return findings


def _pickup_in_past(order: OrderInput, now: datetime) -> bool:
    """The last day of the pickup window is over in the pickup place's own time. A window that is
    still open is not in the past, and a confirmed order gets no warning as its day goes by."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    latest, tz = order.pickup.latest, order.pickup_place.timezone
    return (
        order.status in PRE_ORDER_STATES
        and latest is not None
        and tz is not None
        and latest.day < now.astimezone(tz).date()
    )


def validate_for_confirmation(
    order: OrderInput,
    *,
    today: date,
    now: datetime | None = None,
    limits: LoadTypeLimits | None = None,
    factors: LoadFactors | None = None,
) -> list[Finding]:
    """Everything to show before an order is confirmed: blocking findings stop it, warnings
    leave the decision to the dispatcher. `today` is the date at the user's location (the quote
    validity is a date). `now` is compared with the pickup day in the pickup place's time; without
    it that warning is left out (a save looks at the blocking findings only)."""
    findings = validate_for_save(order)
    is_goods = order.order_type is OrderType.GOODS

    # --- required information (D130)
    if is_goods and order.load_type is None:
        findings.append(Finding(FindingCode.MISSING_LOAD_TYPE, "load_type"))
    findings += _window_required(
        "pickup",
        order.pickup,
        order.pickup_place,
        (
            FindingCode.MISSING_PICKUP_LOCATION,
            FindingCode.MISSING_PICKUP_EARLIEST,
            FindingCode.MISSING_PICKUP_LATEST,
        ),
    )
    findings += _window_required(
        "delivery",
        order.delivery,
        order.delivery_place,
        (
            FindingCode.MISSING_DELIVERY_LOCATION,
            FindingCode.MISSING_DELIVERY_EARLIEST,
            FindingCode.MISSING_DELIVERY_LATEST,
        ),
    )
    if order.delivery_time_type is None:
        findings.append(Finding(FindingCode.MISSING_DELIVERY_TIME_TYPE, "delivery_time_type"))
    if is_goods and not order.lines:
        findings.append(Finding(FindingCode.NO_GOODS_LINES, "lines"))
    if is_goods:
        for index, line in enumerate(order.lines):
            findings += _line_required_findings(index, line, order.load_type)
        if not order.shipper_set:
            findings.append(Finding(FindingCode.SHIPPER_MISSING, "shipper_customer_id"))
        if not order.consignee_set:
            findings.append(Finding(FindingCode.CONSIGNEE_MISSING, "consignee_customer_id"))
    if not order.department_set:
        findings.append(
            Finding(
                FindingCode.MISSING_DEPARTMENT
                if order.departments_exist
                else FindingCode.NO_DEPARTMENTS,
                "department_id",
            )
        )
    elif order.department_archived and order.status in PRE_ORDER_STATES:
        # A confirmed order keeps its archived department (D72); it is moved when needed.
        findings.append(
            Finding(
                FindingCode.ARCHIVED_DEPARTMENT
                if order.departments_exist
                else FindingCode.NO_DEPARTMENTS,
                "department_id",
            )
        )
    if not order.payer_set:
        findings.append(Finding(FindingCode.MISSING_PAYER, "payer_customer_id"))
    if order.customer_po_required and _blank(order.po_number):
        findings.append(Finding(FindingCode.MISSING_PO_NUMBER, "po_number"))

    # --- delivery before pickup, each window in its own place's time zone (not a CHECK)
    pickup, delivery = order.pickup.complete(), order.delivery.complete()
    pickup_tz, delivery_tz = order.pickup_place.timezone, order.delivery_place.timezone
    if (
        pickup is not None
        and delivery is not None
        and pickup_tz is not None
        and delivery_tz is not None
        and not skipped_clock_times(pickup, pickup_tz)
        and not skipped_clock_times(delivery, delivery_tz)
        and delivery_precedes_pickup(pickup, delivery, pickup_tz=pickup_tz, delivery_tz=delivery_tz)
    ):
        findings.append(Finding(FindingCode.DELIVERY_BEFORE_PICKUP, "delivery"))

    # --- dangerous goods
    for index, dg in enumerate(order.dangerous_goods):
        findings += _dg_required_findings(index, dg)

    # --- warnings
    if is_goods and order.load_type is not None and order.lines:
        metrics = compute_metrics([line.load for line in order.lines], factors)
        suggestion = suggest_load_type(metrics.ldm, metrics.actual_weight_kg, limits)
        if (
            suggestion is not None
            and _LOAD_TYPE_RANK[suggestion] > _LOAD_TYPE_RANK[order.load_type]
        ):
            findings.append(
                Finding(FindingCode.LOAD_EXCEEDS_LOAD_TYPE, "load_type", suggestion.value)
            )
    if now is not None and _pickup_in_past(order, now):
        findings.append(Finding(FindingCode.PICKUP_IN_PAST, "pickup"))
    if order.pickup_place.booking_required:
        findings.append(Finding(FindingCode.PICKUP_BOOKING_REQUIRED, "pickup"))
    if order.delivery_place.booking_required:
        findings.append(Finding(FindingCode.DELIVERY_BOOKING_REQUIRED, "delivery"))
    findings += _free_text_findings(order)
    if any(line.odour_emitting for line in order.lines):
        findings.append(Finding(FindingCode.ODOUR_EMITTING_GOODS, "lines"))
    if order.dangerous_goods and order.goods_category in CARE_GOODS:
        findings.append(Finding(FindingCode.ADR_WITH_FOOD, "goods_category"))
    payer_codes = {
        PayerWarning.ORDERER_CHECK: FindingCode.PAYER_ORDERER_CHECK,
        PayerWarning.MANUAL_REQUIRED: FindingCode.PAYER_MANUAL_REQUIRED,
    }
    for note in order.payer_notes:
        findings.append(Finding(payer_codes[note.warning], "payer_customer_id", note.detail))
    if order.payer_archived:
        findings.append(
            Finding(FindingCode.PAYER_CUSTOMER_INACTIVE, "payer_customer_id", "archived")
        )
    # D138: a missing reference never stops the confirmation. The unloading reference usually
    # comes after loading, so it is checked later (Plan Check, 2C-2), not here. Only goods orders
    # carry the customer's goods, so the references do not apply to internal orders (D54).
    if is_goods and order.pickup_place.reference_required and _blank(order.pickup_reference):
        findings.append(Finding(FindingCode.PICKUP_REFERENCE_MISSING, "pickup_reference"))
    if is_goods and order.customer_reference_required and _blank(order.customer_reference):
        findings.append(Finding(FindingCode.CUSTOMER_REFERENCE_MISSING, "customer_reference"))
    if order.duplicate_open_order:
        findings.append(Finding(FindingCode.DUPLICATE_OPEN_ORDER, "customer_reference"))
    for effective in order.holds:
        if not effective.hold.is_active:
            continue
        category = effective.hold.category.value
        if effective.origin is HoldOrigin.TRIP:
            continue  # an order on a trip is confirmed already; the hold shows on its own
        if effective.origin is HoldOrigin.ORDER:
            findings.append(Finding(FindingCode.ORDER_HOLD_ACTIVE, None, category))
            continue
        # The customer's role on the order goes with the category, e.g. `payer:credit` (D140).
        is_payer = effective.origin is HoldOrigin.CUSTOMER_AS_PAYER or (
            order.payer_customer_id is not None
            and effective.hold.customer_id == order.payer_customer_id
        )
        role = "payer" if is_payer else "orderer"
        findings.append(Finding(FindingCode.CUSTOMER_HOLD_ACTIVE, None, f"{role}:{category}"))
    if (
        order.status in (OrderStatus.QUOTE, OrderStatus.QUOTED)
        and order.quote_valid_until is not None
        and order.quote_valid_until < today
    ):
        findings.append(Finding(FindingCode.QUOTE_EXPIRED, "quote_valid_until"))
    return findings
