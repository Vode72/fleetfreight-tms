import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from domain.holds import EffectiveHold, Hold, HoldCategory, HoldOrigin, HoldType
from domain.load_metrics import LineLoad
from domain.order_states import PRE_ORDER_STATES, OrderStatus
from domain.order_validation import (
    SEVERITY,
    DangerousGoodInput,
    Finding,
    FindingCode,
    LineInput,
    OrderInput,
    Place,
    Severity,
    TemperatureInput,
    Window,
    blocking_findings,
    has_blocking,
    new_warnings,
    validate_for_confirmation,
    validate_for_save,
    warning_findings,
)
from domain.orders import GoodsCategory, LoadType, OrderType, PalletType
from domain.payer import PayerNote, PayerWarning
from domain.time_types import TimeBound, TimeType

HEL = ZoneInfo("Europe/Helsinki")
BER = ZoneInfo("Europe/Berlin")
TODAY = date(2026, 12, 8)
C = FindingCode
OWN_ID = uuid.uuid4()


def b(day: int, at: time | None = None, month: int = 12) -> TimeBound:
    return TimeBound(date(2026, month, day), at)


DEMO_LINE = LineInput(
    LineLoad(quantity=20, pallet_type=PalletType.EUR, weight_kg=Decimal(5000)),
    description="Demo printing paper",
    package_type="pallet",
)


def demo_line(**load: object) -> LineInput:
    """The demo line with changes to its load."""
    return replace(DEMO_LINE, load=replace(DEMO_LINE.load, **load))  # type: ignore[arg-type]


def demo_order(**changes: object) -> OrderInput:
    """The demo example (D130): confirmable with no findings at all."""
    order = OrderInput(
        load_type=LoadType.PTL,
        pickup_place=Place(True, HEL),
        delivery_place=Place(True, BER),
        pickup=Window(b(11, time(6)), b(11, time(12))),
        delivery=Window(b(13, time(8)), b(13, time(14))),
        delivery_time_type=TimeType.TERMIN,
        payer_set=True,
        po_number="DEMO-PO-5001",
        customer_po_required=True,
        customer_reference="DEMO-REF-1001",
        department_set=True,
        shipper_set=True,
        consignee_set=True,
        lines=(DEMO_LINE,),
    )
    return replace(order, **changes)  # type: ignore[arg-type]


def codes(findings: list[Finding]) -> set[FindingCode]:
    return {f.code for f in findings}


def confirm(order: OrderInput) -> list[Finding]:
    return validate_for_confirmation(order, today=TODAY)


def full_dg(**changes: object) -> DangerousGoodInput:
    values: dict[str, object] = {
        "un_number": "1263",
        "proper_shipping_name": "PAINT",
        "hazard_class": "3",
        "packing_group": "III",
        "package_count": 8,
        "package_type": "drum",
        "quantity": Decimal(1600),
        "quantity_unit": "l",
        "transport_category": 3,
        "tunnel_code": "D/E",
    }
    values.update(changes)
    return DangerousGoodInput(**values)  # type: ignore[arg-type]


def test_every_code_has_a_severity() -> None:
    assert set(SEVERITY) == set(FindingCode)
    assert SEVERITY[C.DELIVERY_BEFORE_PICKUP] is Severity.BLOCKING
    assert SEVERITY[C.LOAD_EXCEEDS_LOAD_TYPE] is Severity.WARNING
    assert Finding(C.MISSING_PAYER).severity is Severity.BLOCKING


def test_the_demo_example_has_no_findings() -> None:
    assert confirm(demo_order()) == []


def test_an_empty_draft_saves_and_a_missing_value_is_not_a_contradiction() -> None:
    assert validate_for_save(OrderInput()) == []
    half = OrderInput(
        pickup=Window(earliest=b(11)),
        delivery=Window(latest=b(13)),
        delivery_time_type=TimeType.TERMIN,  # no Latest clock time to judge: not a problem yet
        dangerous_goods=(DangerousGoodInput(),),
    )
    assert validate_for_save(half) == []


# --- required at confirmation


def test_an_empty_order_lists_everything_that_is_missing_d130() -> None:
    findings = confirm(OrderInput())
    assert codes(findings) == {
        C.MISSING_LOAD_TYPE,
        C.MISSING_PICKUP_LOCATION,
        C.MISSING_PICKUP_EARLIEST,
        C.MISSING_PICKUP_LATEST,
        C.MISSING_DELIVERY_LOCATION,
        C.MISSING_DELIVERY_EARLIEST,
        C.MISSING_DELIVERY_LATEST,
        C.MISSING_DELIVERY_TIME_TYPE,
        C.NO_GOODS_LINES,
        C.MISSING_PAYER,
        C.MISSING_DEPARTMENT,
        C.SHIPPER_MISSING,
        C.CONSIGNEE_MISSING,
    }
    assert has_blocking(findings)
    # D143: a missing party only warns
    assert codes(warning_findings(findings)) == {C.SHIPPER_MISSING, C.CONSIGNEE_MISSING}


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"load_type": None}, C.MISSING_LOAD_TYPE),
        ({"pickup_place": Place()}, C.MISSING_PICKUP_LOCATION),
        ({"delivery_place": Place()}, C.MISSING_DELIVERY_LOCATION),
        ({"pickup": Window(latest=b(11))}, C.MISSING_PICKUP_EARLIEST),
        ({"pickup": Window(earliest=b(11))}, C.MISSING_PICKUP_LATEST),
        ({"delivery": Window(latest=b(13, time(14)))}, C.MISSING_DELIVERY_EARLIEST),
        ({"delivery": Window(earliest=b(13))}, C.MISSING_DELIVERY_LATEST),
        ({"delivery_time_type": None}, C.MISSING_DELIVERY_TIME_TYPE),
        ({"lines": ()}, C.NO_GOODS_LINES),
        ({"payer_set": False}, C.MISSING_PAYER),
        ({"department_set": False}, C.MISSING_DEPARTMENT),
        ({"department_set": False, "departments_exist": False}, C.NO_DEPARTMENTS),
        ({"lines": (demo_line(weight_kg=None),)}, C.MISSING_LINE_WEIGHT),
        ({"lines": (replace(DEMO_LINE, description=" "),)}, C.MISSING_LINE_DESCRIPTION),
        ({"lines": (demo_line(quantity=None, declared_ldm=Decimal(8)),)}, C.MISSING_LINE_QUANTITY),
        ({"po_number": None}, C.MISSING_PO_NUMBER),
        ({"po_number": "  "}, C.MISSING_PO_NUMBER),
    ],
)
def test_each_required_value_blocks_on_its_own(
    changes: dict[str, object], code: FindingCode
) -> None:
    findings = confirm(demo_order(**changes))
    assert code in codes(findings)
    assert has_blocking(findings)


def test_the_po_number_is_required_only_when_the_customer_says_so() -> None:
    assert confirm(demo_order(po_number=None, customer_po_required=False)) == []


def test_only_a_goods_order_needs_a_load_type_and_lines() -> None:
    wash = demo_order(order_type=OrderType.WASHING, load_type=None, lines=())
    assert confirm(wash) == []


def test_a_transfer_may_deliver_to_the_pickup_place() -> None:
    same = Place(True, HEL)
    transfer = demo_order(
        order_type=OrderType.TRANSFER,
        load_type=None,
        lines=(),
        pickup_place=same,
        delivery_place=same,
    )
    assert confirm(transfer) == []


# --- structure (also at save)


def test_latest_before_earliest() -> None:
    order = demo_order(pickup=Window(b(11, time(12)), b(11, time(6))))
    assert codes(validate_for_save(order)) == {C.PICKUP_LATEST_BEFORE_EARLIEST}
    order = demo_order(delivery=Window(b(14), b(13)), delivery_time_type=TimeType.ETA)
    assert codes(validate_for_save(order)) == {C.DELIVERY_LATEST_BEFORE_EARLIEST}


def test_a_date_only_latest_is_the_end_of_the_day() -> None:
    same_day = demo_order(pickup=Window(b(11, time(23)), b(11)))
    assert validate_for_save(same_day) == []


@pytest.mark.parametrize(
    ("delivery_type", "window", "code"),
    [
        (TimeType.FIX, Window(b(13), b(14)), C.FIX_DAYS_DIFFER),
        (TimeType.FIX, Window(b(13, time(8)), b(13)), C.FIX_CLOCK_TIME_MISMATCH),
        (TimeType.TERMIN, Window(b(13), b(13)), C.TERMIN_NEEDS_CLOCK_TIME),
    ],
)
def test_delivery_time_type_structure(
    delivery_type: TimeType, window: Window, code: FindingCode
) -> None:
    findings = validate_for_save(demo_order(delivery_time_type=delivery_type, delivery=window))
    assert codes(findings) == {code}


@pytest.mark.parametrize(
    "window",
    [
        Window(b(13), b(13)),  # the whole day
        Window(b(13, time(10)), b(13, time(10))),  # an exact time
        Window(b(13, time(10)), b(13, time(12))),  # a range
    ],
)
def test_fix_forms_are_valid(window: Window) -> None:
    assert validate_for_save(demo_order(delivery_time_type=TimeType.FIX, delivery=window)) == []


def test_eta_and_to_be_agreed_have_no_structure_rule() -> None:
    for time_type in (TimeType.ETA, TimeType.TO_BE_AGREED):
        order = demo_order(delivery_time_type=time_type, delivery=Window(b(13), b(15)))
        assert validate_for_save(order) == []


def test_daylight_saving_skipped_time_is_rejected_at_save_in_the_places_zone() -> None:
    # 29.3.2026 03:30 does not exist in Helsinki; it does in Lagos-like zones and in UTC.
    gap = Window(b(29, time(3, 30), month=3), b(29, time(5), month=3))
    order = demo_order(pickup=gap)
    assert codes(validate_for_save(order)) == {C.PICKUP_TIME_SKIPPED_BY_DST}
    assert validate_for_save(replace(order, pickup_place=Place(True, ZoneInfo("UTC")))) == []
    # Berlin changes at 02:00, so 03:30 exists there; in Helsinki the delivery time is skipped.
    delivery_gap = demo_order(
        delivery=gap,
        delivery_time_type=TimeType.ETA,
        delivery_place=Place(True, HEL),
        pickup=Window(b(1, month=3), b(2, month=3)),
    )
    assert codes(validate_for_save(delivery_gap)) == {C.DELIVERY_TIME_SKIPPED_BY_DST}


def test_a_skipped_time_in_an_incomplete_window_is_also_rejected() -> None:
    order = demo_order(pickup=Window(earliest=b(29, time(3, 30), month=3)))
    assert C.PICKUP_TIME_SKIPPED_BY_DST in codes(validate_for_save(order))


def test_the_repeated_hour_in_autumn_is_fine() -> None:
    repeated = Window(b(25, time(3, 30), month=10), b(25, time(5), month=10))
    assert validate_for_save(demo_order(pickup=repeated)) == []


def test_no_zone_no_dst_check() -> None:
    order = demo_order(
        pickup_place=Place(True, None),
        pickup=Window(b(29, time(3, 30), month=3), b(29, time(5), month=3)),
    )
    assert validate_for_save(order) == []


# --- delivery before pickup, in the places' zones


def test_delivery_before_pickup_blocks() -> None:
    order = demo_order(delivery=Window(b(9, time(8)), b(9, time(14))))
    assert C.DELIVERY_BEFORE_PICKUP in codes(confirm(order))


def test_delivery_on_the_pickup_day_is_fine() -> None:
    order = demo_order(delivery=Window(b(11, time(14)), b(11, time(18))))
    assert C.DELIVERY_BEFORE_PICKUP not in codes(confirm(order))


def test_delivery_before_pickup_uses_each_places_time_zone() -> None:
    """Pickup Helsinki from 11.12. 09:00 (07:00 UTC); delivery Berlin by 11.12. 08:30 is 07:30
    UTC, after the pickup start. Read as one zone it would look earlier than the pickup."""
    order = demo_order(
        pickup=Window(b(11, time(9)), b(11, time(12))),
        delivery=Window(b(11, time(7)), b(11, time(8, 30))),
        delivery_time_type=TimeType.TERMIN,
    )
    assert C.DELIVERY_BEFORE_PICKUP not in codes(confirm(order))
    # By 11.12. 07:30 in Berlin is 06:30 UTC, before the pickup begins at 07:00 UTC.
    earlier = replace(order, delivery=Window(b(11, time(7)), b(11, time(7, 30))))
    assert C.DELIVERY_BEFORE_PICKUP in codes(confirm(earlier))


def test_no_time_zone_no_ordering_check() -> None:
    order = demo_order(
        delivery_place=Place(True, None), delivery=Window(b(9, time(8)), b(9, time(14)))
    )
    assert C.DELIVERY_BEFORE_PICKUP not in codes(confirm(order))


def test_a_skipped_time_does_not_crash_the_ordering_check() -> None:
    order = demo_order(
        delivery=Window(b(29, time(3, 30), month=3), b(29, time(5), month=3)),
        delivery_time_type=TimeType.ETA,
        delivery_place=Place(True, HEL),
    )
    assert C.DELIVERY_TIME_SKIPPED_BY_DST in codes(confirm(order))


# --- temperature


def test_temperature_rules() -> None:
    d = Decimal
    assert codes(validate_for_save(demo_order(temperature=TemperatureInput()))) == {
        C.TEMPERATURE_EMPTY
    }
    ok = (
        TemperatureInput(min_c=d("2"), max_c=d("8")),
        TemperatureInput(max_c=d("-18")),
        TemperatureInput(min_c=d("2")),
        TemperatureInput(setpoint_c=d("4")),
        TemperatureInput(d("4"), d("2"), d("8")),
        TemperatureInput(d("2"), d("2"), d("8")),
    )
    for temperature in ok:
        assert validate_for_save(demo_order(temperature=temperature)) == []
    inverted = TemperatureInput(min_c=d("8"), max_c=d("2"))
    assert codes(validate_for_save(demo_order(temperature=inverted))) == {
        C.TEMPERATURE_MIN_ABOVE_MAX
    }
    outside = TemperatureInput(d("9"), d("2"), d("8"))
    assert codes(validate_for_save(demo_order(temperature=outside))) == {
        C.TEMPERATURE_SETPOINT_OUTSIDE_RANGE
    }
    below_only = TemperatureInput(d("1"), min_c=d("2"))
    assert codes(validate_for_save(demo_order(temperature=below_only))) == {
        C.TEMPERATURE_SETPOINT_OUTSIDE_RANGE
    }


# --- dangerous goods


def adr_order(*dgs: DangerousGoodInput) -> OrderInput:
    return demo_order(dangerous_goods=dgs)


def test_a_complete_dangerous_goods_row_is_clean() -> None:
    assert confirm(adr_order(full_dg())) == []


def test_dangerous_goods_row_shape_is_checked_at_save() -> None:
    cases: dict[FindingCode, dict[str, object]] = {
        C.DG_UN_INVALID: {"un_number": "126"},
        C.DG_CLASS_INVALID: {"hazard_class": "10"},
        C.DG_PACKING_GROUP_INVALID: {"packing_group": "IV"},
        C.DG_CATEGORY_INVALID: {"transport_category": 5},
        C.DG_QUANTITY_NOT_POSITIVE: {"quantity": Decimal(0)},
        C.DG_PACKAGES_NOT_POSITIVE: {"package_count": 0},
        C.DG_LIMITED_AND_EXCEPTED: {"limited_quantity": True, "excepted_quantity": True},
    }
    for code, change in cases.items():
        findings = validate_for_save(adr_order(full_dg(**change)))
        assert codes(findings) == {code}, code
        assert findings[0].path is not None and findings[0].path.startswith("dangerous_goods[0]")


def test_dangerous_goods_draft_may_be_incomplete_at_save() -> None:
    assert validate_for_save(adr_order(DangerousGoodInput())) == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"un_number": None}, C.DG_UN_MISSING),
        ({"proper_shipping_name": " "}, C.DG_NAME_MISSING),
        ({"hazard_class": None}, C.DG_CLASS_MISSING),
        ({"package_count": None}, C.DG_PACKAGES_MISSING),
        ({"package_type": None}, C.DG_PACKAGES_MISSING),
        ({"quantity": None}, C.DG_QUANTITY_MISSING),
        ({"quantity_unit": None}, C.DG_QUANTITY_MISSING),
        ({"transport_category": None}, C.DG_CATEGORY_MISSING),
    ],
)
def test_dangerous_goods_required_data_blocks_confirmation(
    change: dict[str, object], code: FindingCode
) -> None:
    findings = confirm(adr_order(full_dg(**change)))
    assert code in codes(findings)
    assert has_blocking(findings)


def test_transport_category_is_not_required_for_limited_and_excepted_quantities() -> None:
    for exempt in ({"limited_quantity": True}, {"excepted_quantity": True}):
        findings = confirm(adr_order(full_dg(transport_category=None, **exempt)))
        assert C.DG_CATEGORY_MISSING not in codes(findings)


def test_missing_packing_group_and_tunnel_code_only_warn() -> None:
    findings = confirm(adr_order(full_dg(packing_group=None, tunnel_code=None)))
    assert codes(findings) == {C.DG_PACKING_GROUP_MISSING, C.DG_TUNNEL_CODE_MISSING}
    assert not has_blocking(findings)


@pytest.mark.parametrize("hazard_class", ["2", "5.2", "6.2", "7"])
def test_no_packing_group_warning_for_classes_without_one(hazard_class: str) -> None:
    """D136, ADR 2.1.1.3."""
    findings = confirm(adr_order(full_dg(hazard_class=hazard_class, packing_group=None)))
    assert C.DG_PACKING_GROUP_MISSING not in codes(findings)


@pytest.mark.parametrize("hazard_class", ["3", "4.1", "4.2", "4.3", "5.1", "6.1", "8", "9"])
def test_packing_group_warning_for_the_other_classes(hazard_class: str) -> None:
    findings = confirm(adr_order(full_dg(hazard_class=hazard_class, packing_group=None)))
    assert C.DG_PACKING_GROUP_MISSING in codes(findings)


def test_no_packing_group_warning_for_self_reactive_class_4_1() -> None:
    """ADR 2.1.1.3: self-reactive substances of Class 4.1 (UN 3221-3240) have no packing group."""
    for un_number in ("3221", "3240"):
        row = full_dg(hazard_class="4.1", un_number=un_number, packing_group=None)
        assert C.DG_PACKING_GROUP_MISSING not in codes(confirm(adr_order(row)))
    row = full_dg(hazard_class="4.1", un_number="1325", packing_group=None)
    assert C.DG_PACKING_GROUP_MISSING in codes(confirm(adr_order(row)))


@pytest.mark.parametrize("category", [GoodsCategory.FEED, GoodsCategory.MEDICINE])
def test_dangerous_goods_with_feed_or_medicine_warns(category: GoodsCategory) -> None:
    """D136 (Toni 8.12.2026): the food warning covers feed and medicine too."""
    order = demo_order(dangerous_goods=(full_dg(),), goods_category=category)
    assert codes(confirm(order)) == {C.ADR_WITH_FOOD}


def test_dangerous_goods_on_a_food_order_warns() -> None:
    order = demo_order(dangerous_goods=(full_dg(),), goods_category=GoodsCategory.FOOD)
    findings = confirm(order)
    assert codes(findings) == {C.ADR_WITH_FOOD}
    assert not has_blocking(findings)
    assert Finding(C.ADR_WITH_FOOD, "goods_category") in findings
    for category in (GoodsCategory.CHEMICAL, GoodsCategory.GENERAL, None):
        assert confirm(replace(order, goods_category=category)) == []
    assert confirm(demo_order(goods_category=GoodsCategory.FOOD)) == []  # no DG row, no warning


def test_class_1_is_valid_data_but_blocks_confirmation_d110() -> None:
    row = full_dg(hazard_class="1")
    assert validate_for_save(adr_order(row)) == []
    findings = confirm(adr_order(row))
    assert codes(findings) == {C.DG_CLASS_1_NOT_CARRIED}
    assert has_blocking(findings)


def test_the_tunnel_code_is_free_text() -> None:
    assert confirm(adr_order(full_dg(tunnel_code="(B/D)"))) == []
    assert confirm(adr_order(full_dg(tunnel_code="anything"))) == []


def test_findings_name_the_row() -> None:
    findings = confirm(adr_order(full_dg(), full_dg(un_number=None)))
    assert Finding(C.DG_UN_MISSING, "dangerous_goods[1].un_number") in findings


# --- warnings


def test_load_exceeds_the_chosen_load_type_suggests_the_next() -> None:
    findings = confirm(demo_order(load_type=LoadType.LTL))
    assert findings == [Finding(C.LOAD_EXCEEDS_LOAD_TYPE, "load_type", "PTL")]
    assert not has_blocking(findings)


def test_a_bigger_chosen_load_type_than_suggested_is_fine() -> None:
    # The customer books a full truck for a small load: not a finding.
    assert confirm(demo_order(load_type=LoadType.FTL)) == []


def test_no_load_warning_without_lines_or_metrics() -> None:
    assert C.LOAD_EXCEEDS_LOAD_TYPE not in codes(confirm(demo_order(lines=(LineInput(),))))


def test_booking_required_places_warn_d120() -> None:
    order = demo_order(pickup_place=Place(True, HEL, True), delivery_place=Place(True, BER, True))
    assert codes(confirm(order)) == {C.PICKUP_BOOKING_REQUIRED, C.DELIVERY_BOOKING_REQUIRED}


def test_odour_emitting_goods_warn_d110() -> None:
    line = replace(DEMO_LINE, odour_emitting=True)
    assert codes(confirm(demo_order(lines=(line,)))) == {C.ODOUR_EMITTING_GOODS}


def test_duplicate_open_order_warns() -> None:
    assert codes(confirm(demo_order(duplicate_open_order=True))) == {C.DUPLICATE_OPEN_ORDER}


def test_active_holds_warn_and_released_ones_do_not_d117() -> None:
    def hold(**kw: object) -> Hold:
        return Hold(uuid.uuid4(), HoldType.PLANNING, HoldCategory.CREDIT, "Demo", **kw)  # type: ignore[arg-type]

    customer = EffectiveHold(hold(customer_id=uuid.uuid4()), HoldOrigin.CUSTOMER_AS_ORDERER)
    own = EffectiveHold(hold(order_id=uuid.uuid4()), HoldOrigin.ORDER)
    findings = confirm(demo_order(holds=(customer, own)))
    assert codes(findings) == {C.CUSTOMER_HOLD_ACTIVE, C.ORDER_HOLD_ACTIVE}
    assert not has_blocking(findings)  # a hold does not stop confirming
    # the customer's role goes with the category (D140, 21.12.2026)
    assert Finding(C.CUSTOMER_HOLD_ACTIVE, None, "orderer:credit") in findings
    assert Finding(C.ORDER_HOLD_ACTIVE, None, "credit") in findings
    payer = EffectiveHold(hold(customer_id=uuid.uuid4()), HoldOrigin.CUSTOMER_AS_PAYER)
    assert confirm(demo_order(holds=(payer,))) == [
        Finding(C.CUSTOMER_HOLD_ACTIVE, None, "payer:credit")
    ]
    # an orderer that also pays is reported once, with the payer's role
    paying = hold(customer_id=uuid.uuid4())
    orderer = EffectiveHold(paying, HoldOrigin.CUSTOMER_AS_ORDERER)
    assert confirm(demo_order(holds=(orderer,), payer_customer_id=paying.customer_id)) == [
        Finding(C.CUSTOMER_HOLD_ACTIVE, None, "payer:credit")
    ]
    from datetime import UTC, datetime

    released = EffectiveHold(
        hold(customer_id=uuid.uuid4(), released_at=datetime(2026, 12, 1, tzinfo=UTC)),
        HoldOrigin.CUSTOMER_AS_PAYER,
    )
    assert confirm(demo_order(holds=(released,))) == []


def test_an_expired_quote_is_only_a_warning_d132() -> None:
    quote = demo_order(status=OrderStatus.QUOTE, quote_valid_until=date(2026, 12, 7))
    findings = confirm(quote)
    assert findings == [Finding(C.QUOTE_EXPIRED, "quote_valid_until")]
    assert not has_blocking(findings)
    assert confirm(replace(quote, quote_valid_until=TODAY)) == []  # valid through the day
    assert confirm(replace(quote, status=OrderStatus.RECEIVED)) == []
    assert confirm(replace(quote, status=OrderStatus.QUOTED)) == findings


def test_free_text_hints_warn_when_the_structure_is_missing() -> None:
    texts = {
        "pickup_instruction": "Keep at +2...+8 C. Call before arrival, book a time slot.",
        "note_carrier": "ref ABC12345 / mail driver@demo.example.com",
    }
    order = demo_order(
        texts=texts, customer_reference=None, po_number=None, customer_po_required=False
    )
    findings = confirm(order)
    assert codes(findings) == {
        C.FREE_TEXT_TEMPERATURE,
        C.FREE_TEXT_APPOINTMENT,
        C.FREE_TEXT_REFERENCE,
        C.FREE_TEXT_EMAIL,
    }
    assert not has_blocking(findings)
    by_code = {f.code: f for f in findings}
    assert by_code[C.FREE_TEXT_TEMPERATURE].path == "pickup_instruction"
    assert by_code[C.FREE_TEXT_EMAIL].path == "note_carrier"


def test_free_text_hints_are_quiet_when_the_fields_are_filled() -> None:
    texts = {"pickup_instruction": "Keep at +2...+8 C", "note_carrier": "ref ABC12345"}
    order = demo_order(
        texts=texts, temperature=TemperatureInput(min_c=Decimal(2), max_c=Decimal(8))
    )
    assert confirm(order) == []  # temperature given, a reference and a PO number given


def test_loading_and_unloading_reference_hints_follow_their_own_fields() -> None:
    texts = {"note_carrier": "lastausviite 4455-A, purkuviite 99001"}
    # a customer reference and a PO number do not quiet them
    order = demo_order(texts=texts)
    assert codes(confirm(order)) == {
        C.FREE_TEXT_PICKUP_REFERENCE,
        C.FREE_TEXT_DELIVERY_REFERENCE,
    }
    assert not has_blocking(confirm(order))
    filled = replace(order, pickup_reference="DEMO-LOAD-1", delivery_reference="DEMO-UNLOAD-1")
    assert confirm(filled) == []


def test_one_warning_per_kind() -> None:
    texts = {"a": "a@b.example.com", "b": "c@d.example.com"}
    assert [f.code for f in confirm(demo_order(texts=texts))] == [C.FREE_TEXT_EMAIL]


# --- the payer suggestion's warnings (D136, D140)


def test_an_archived_payer_is_a_warning() -> None:
    """D140 (21.12.2026): the payer, suggested or manual, has no active customer card."""
    findings = confirm(demo_order(payer_archived=True))
    assert findings == [Finding(C.PAYER_CUSTOMER_INACTIVE, "payer_customer_id", "archived")]
    assert not has_blocking(findings)


def test_payer_notes_become_warnings_with_their_detail() -> None:
    notes = (
        PayerNote(PayerWarning.ORDERER_CHECK, "FOB"),
        PayerNote(PayerWarning.MANUAL_REQUIRED, "DAP:shipper"),
    )
    findings = confirm(demo_order(payer_notes=notes))
    assert findings == [
        Finding(C.PAYER_ORDERER_CHECK, "payer_customer_id", "FOB"),
        Finding(C.PAYER_MANUAL_REQUIRED, "payer_customer_id", "DAP:shipper"),
    ]
    assert not has_blocking(findings)
    assert confirm(demo_order()) == []


# --- every CHECK the input can break is a finding at save (no IntegrityError, no ValueError)


@pytest.mark.parametrize(
    ("order", "code", "path"),
    [
        (demo_order(order_type=OrderType.WASHING), C.LOAD_TYPE_NOT_ALLOWED, "load_type"),
        (demo_order(customer_reference="  "), C.TEXT_BLANK, "customer_reference"),
        (
            demo_order(incoterm_code="DAP", incoterm_place=" "),
            C.TEXT_BLANK,
            "incoterm_place",
        ),
        (
            demo_order(incoterm_place="Hamburg"),
            C.INCOTERM_PLACE_WITHOUT_CODE,
            "incoterm_place",
        ),
        (
            demo_order(order_id=OWN_ID, split_from_order_id=OWN_ID),
            C.ORDER_REFERENCES_ITSELF,
            "split_from_order_id",
        ),
        (
            demo_order(order_id=OWN_ID, caused_by_order_id=OWN_ID),
            C.ORDER_REFERENCES_ITSELF,
            "caused_by_order_id",
        ),
        (
            demo_order(order_id=OWN_ID, copied_from_order_id=OWN_ID),
            C.ORDER_REFERENCES_ITSELF,
            "copied_from_order_id",
        ),
        (demo_order(po_number=""), C.TEXT_BLANK, "po_number"),
        (
            demo_order(declared_value_cents=100, declared_value_currency="eur"),
            C.DECLARED_VALUE_CURRENCY_INVALID,
            "declared_value_currency",
        ),
        (
            demo_order(declared_value_cents=-1, declared_value_currency="EUR"),
            C.DECLARED_VALUE_NEGATIVE,
            "declared_value_cents",
        ),
        (
            demo_order(declared_value_cents=100),
            C.DECLARED_VALUE_INCOMPLETE,
            "declared_value_cents",
        ),
        (
            demo_order(declared_value_currency="EUR"),
            C.DECLARED_VALUE_INCOMPLETE,
            "declared_value_cents",
        ),
        (
            demo_order(temperature=TemperatureInput(setpoint_c=Decimal(4), tolerance_min=-1)),
            C.TEMPERATURE_TOLERANCE_NEGATIVE,
            "temperature",
        ),
    ],
)
def test_order_level_checks_are_findings_at_save(
    order: OrderInput, code: FindingCode, path: str
) -> None:
    findings = validate_for_save(order)
    assert findings == [Finding(code, path)]
    assert has_blocking(findings)


@pytest.mark.parametrize(
    ("load", "path"),
    [
        (LineLoad(quantity=0), "quantity"),
        (LineLoad(length_cm=0), "length_cm"),
        (LineLoad(width_cm=-5), "width_cm"),
        (LineLoad(height_cm=0), "height_cm"),
        (LineLoad(weight_kg=Decimal(0)), "weight_kg"),
        (LineLoad(volume_m3=Decimal("-1")), "volume_m3"),
        (LineLoad(declared_ldm=Decimal(0)), "declared_ldm"),
        (LineLoad(declared_pallet_places=0), "declared_pallet_places"),
    ],
)
def test_an_invalid_line_value_is_a_finding_and_does_not_crash(load: LineLoad, path: str) -> None:
    order = demo_order(lines=(LineInput(LineLoad(quantity=1)), LineInput(load)))
    expected = [Finding(C.LINE_VALUE_NOT_POSITIVE, f"lines[1].{path}")]
    assert validate_for_save(order) == expected
    assert Finding(C.LINE_VALUE_NOT_POSITIVE, f"lines[1].{path}") in confirm(order)  # no crash


@pytest.mark.parametrize(
    ("line", "path"),
    [
        (LineInput(inner_quantity=0), "inner_quantity"),
        (LineInput(description=" "), "description"),
        (LineInput(package_type=""), "package_type"),
        (LineInput(inner_package_type="  "), "inner_package_type"),
    ],
)
def test_other_line_checks_are_findings_at_save(line: LineInput, path: str) -> None:
    findings = validate_for_save(demo_order(lines=(line,)))
    assert [f.path for f in findings] == [f"lines[0].{path}"]


@pytest.mark.parametrize(
    ("change", "code", "path"),
    [
        ({"quantity_unit": "t"}, C.DG_UNIT_INVALID, "quantity_unit"),
        ({"subsidiary_hazards": ("3", "10")}, C.DG_SUBSIDIARY_HAZARD_INVALID, "subsidiary_hazards"),
        ({"proper_shipping_name": " "}, C.TEXT_BLANK, "proper_shipping_name"),
        ({"package_type": ""}, C.TEXT_BLANK, "package_type"),
        ({"tunnel_code": "  "}, C.TEXT_BLANK, "tunnel_code"),
    ],
)
def test_other_dangerous_goods_checks_are_findings_at_save(
    change: dict[str, object], code: FindingCode, path: str
) -> None:
    findings = validate_for_save(adr_order(full_dg(**change)))
    assert findings == [Finding(code, f"dangerous_goods[0].{path}", findings[0].detail)]


def test_valid_subsidiary_hazards_and_units_pass() -> None:
    assert (
        validate_for_save(adr_order(full_dg(subsidiary_hazards=("6.1", "8"), quantity_unit="kg")))
        == []
    )


def test_pointing_at_another_order_is_fine() -> None:
    other = uuid.uuid4()
    assert validate_for_save(demo_order(order_id=OWN_ID, copied_from_order_id=other)) == []


# --- loading and unloading references (D138)


def test_a_missing_loading_reference_is_a_warning_when_the_pickup_place_asks_for_it() -> None:
    asking = Place(True, HEL, reference_required=True)
    found = [
        f for f in confirm(demo_order(pickup_place=asking)) if f.code is C.PICKUP_REFERENCE_MISSING
    ]
    assert found == [Finding(C.PICKUP_REFERENCE_MISSING, "pickup_reference")]
    assert found[0].severity is Severity.WARNING
    assert C.PICKUP_REFERENCE_MISSING not in codes(
        confirm(demo_order(pickup_place=asking, pickup_reference="DEMO-LOAD-1"))
    )
    assert C.PICKUP_REFERENCE_MISSING not in codes(confirm(demo_order()))


def test_the_unloading_reference_is_not_checked_at_confirmation() -> None:
    asking = Place(True, BER, reference_required=True)
    assert codes(confirm(demo_order(delivery_place=asking))) == set()


def test_a_missing_customer_reference_is_a_warning_when_the_customer_asks_for_it() -> None:
    order = demo_order(customer_reference=None, customer_reference_required=True)
    found = [f for f in confirm(order) if f.code is C.CUSTOMER_REFERENCE_MISSING]
    assert found == [Finding(C.CUSTOMER_REFERENCE_MISSING, "customer_reference")]
    assert found[0].severity is Severity.WARNING
    assert C.CUSTOMER_REFERENCE_MISSING not in codes(confirm(demo_order(customer_reference=None)))
    assert not codes(confirm(demo_order(customer_reference_required=True)))


def test_the_references_apply_only_to_goods_orders() -> None:
    wash = demo_order(
        order_type=OrderType.WASHING,
        load_type=None,
        lines=(),
        pickup_place=Place(True, HEL, reference_required=True),
        customer_reference=None,
        customer_reference_required=True,
    )
    assert confirm(wash) == []


@pytest.mark.parametrize("name", ["pickup_reference", "delivery_reference"])
def test_a_blank_reference_is_a_contradiction(name: str) -> None:
    findings = validate_for_save(demo_order(**{name: " "}))
    assert findings == [Finding(C.TEXT_BLANK, name)]


# --- D143: what a goods line needs, and the new warnings


def line_codes(line: LineInput, **order: object) -> set[FindingCode]:
    return codes(confirm(demo_order(lines=(line,), **order)))


def test_a_line_needs_a_package_type_or_a_pallet_type_that_says_the_package() -> None:
    eur_only = replace(DEMO_LINE, package_type=None)
    assert line_codes(eur_only) == set()
    size = {"declared_ldm": Decimal(8)}
    neither = replace(demo_line(pallet_type=None, **size), package_type=None)
    assert line_codes(neither) == {C.MISSING_LINE_PACKAGE}
    assert line_codes(demo_line(pallet_type=None, **size)) == set()
    # "Other" tells nothing of the package by itself
    other = replace(demo_line(pallet_type=PalletType.OTHER, **size), package_type=None)
    assert line_codes(other) == {C.MISSING_LINE_PACKAGE}
    assert line_codes(replace(other, package_type="crate")) == set()
    # both "other": the user is told, but the confirmation is not stopped
    unspecific = confirm(demo_order(lines=(replace(other, package_type="other"),)))
    assert codes(unspecific) == {C.LINE_PACKAGE_UNSPECIFIC}
    assert blocking_findings(unspecific) == []
    assert line_codes(demo_line(pallet_type=None, **size)) == set()
    assert line_codes(replace(DEMO_LINE, package_type="other")) == set()


def test_only_the_warnings_not_shown_are_new() -> None:
    warned = Finding(C.LINE_LDM_DEVIATES, "lines[0].declared_ldm", "5.0:8.0")
    blocking = Finding(C.MISSING_PAYER, "payer_customer_id")
    shown = [(warned.code.value, warned.path, warned.detail)]
    assert new_warnings([warned, blocking], shown) == []
    assert new_warnings([warned, blocking], []) == [warned]
    # the same warning on another row, or with another figure, has not been seen
    moved = replace(warned, path="lines[1].declared_ldm")
    changed = replace(warned, detail="4.0:8.0")
    assert new_warnings([warned, moved, changed], shown) == [moved, changed]


@pytest.mark.parametrize(
    ("load", "missing"),
    [
        ({}, True),
        ({"declared_ldm": Decimal(8)}, False),
        ({"volume_m3": Decimal(12)}, False),
        ({"length_cm": 120, "width_cm": 80}, False),  # the LDM is computed
        ({"length_cm": 120, "height_cm": 100}, True),  # neither can be computed
        ({"pallet_type": PalletType.FIN}, False),
    ],
)
def test_a_line_needs_ldm_or_volume_given_or_computed(
    load: dict[str, object], missing: bool
) -> None:
    line = demo_line(**{"pallet_type": None, **load})
    found = confirm(demo_order(lines=(line,)))
    assert (C.MISSING_LINE_SIZE in codes(found)) is missing
    if missing:
        assert [(f.path, f.severity) for f in found] == [("lines[0]", Severity.BLOCKING)]


@pytest.mark.parametrize("load_type", [LoadType.PTL, LoadType.LTL])
def test_a_quantity_is_required_on_ptl_and_ltl(load_type: LoadType) -> None:
    line = demo_line(quantity=None, declared_ldm=Decimal(3), weight_kg=Decimal(900))
    found = confirm(demo_order(lines=(line,), load_type=load_type))
    assert Finding(C.MISSING_LINE_QUANTITY, "lines[0].quantity") in blocking_findings(found)


def test_a_missing_quantity_only_warns_on_an_ftl() -> None:
    line = demo_line(quantity=None, declared_ldm=Decimal("13.6"))
    found = confirm(demo_order(lines=(line,), load_type=LoadType.FTL))
    assert found == [Finding(C.FTL_LINE_QUANTITY_MISSING, "lines[0].quantity")]
    assert not has_blocking(found)


def test_a_declared_ldm_far_from_the_computed_one_warns() -> None:
    # 20 EUR pallets are 8.0 LDM
    found = confirm(demo_order(lines=(demo_line(declared_ldm=Decimal("5.0")),)))
    assert found == [Finding(C.LINE_LDM_DEVIATES, "lines[0].declared_ldm", "5.00:8.00")]
    assert not has_blocking(found)


@pytest.mark.parametrize("load_type", list(LoadType))
def test_a_line_with_only_a_volume_warns_of_its_missing_ldm(load_type: LoadType) -> None:
    line = demo_line(pallet_type=None, volume_m3=Decimal(12), weight_kg=Decimal(900))
    found = confirm(demo_order(lines=(line,), load_type=load_type))
    assert found == [Finding(C.LINE_LDM_MISSING, "lines[0].declared_ldm")]
    assert not has_blocking(found)


def test_an_archived_department_stops_only_the_confirmation() -> None:
    archived = demo_order(department_archived=True)
    assert confirm(archived) == [Finding(C.ARCHIVED_DEPARTMENT, "department_id")]
    assert has_blocking(confirm(archived)) and validate_for_save(archived) == []
    # with nothing to choose instead, the message says so
    assert codes(confirm(replace(archived, departments_exist=False))) == {C.NO_DEPARTMENTS}
    for status in (OrderStatus.OPEN, OrderStatus.DELIVERED, OrderStatus.CANCELLED):
        assert confirm(replace(archived, status=status)) == []


def test_the_line_rules_concern_goods_orders_and_only_the_confirmation() -> None:
    empty = LineInput(LineLoad())
    wash = demo_order(
        order_type=OrderType.WASHING, load_type=None, lines=(empty,), shipper_set=False
    )
    assert confirm(wash) == []
    assert validate_for_save(demo_order(lines=(empty,), department_set=False)) == []


def test_every_order_type_needs_a_department() -> None:
    for order_type in OrderType:
        order = demo_order(order_type=order_type, department_set=False)
        assert C.MISSING_DEPARTMENT in codes(confirm(order)), order_type


def test_a_pickup_day_that_has_passed_at_the_pickup_place_warns() -> None:
    # The window's last day is the 11th in Helsinki, which ends at 22:00 UTC.
    def findings(now: datetime, **changes: object) -> list[Finding]:
        return validate_for_confirmation(demo_order(**changes), today=TODAY, now=now)

    warning = Finding(C.PICKUP_IN_PAST, "pickup")
    day_end = datetime(2026, 12, 11, 22, tzinfo=UTC)
    before, after = day_end - timedelta(minutes=1), day_end
    assert warning.severity is Severity.WARNING
    assert findings(before) == []
    assert findings(after) == [warning]
    # the place's own time decides: in Berlin the day lasts an hour longer
    assert findings(after, pickup_place=Place(True, BER)) == []
    # a window of several days is over after its last day
    assert findings(after, pickup=Window(b(11), b(12))) == []
    for status in OrderStatus:
        expected = [warning] if status in PRE_ORDER_STATES else []
        assert findings(after, status=status) == expected, status
    # nothing to compare: no warning, and never a guess from a naive time
    assert warning not in findings(after, pickup=Window(b(11), None))
    assert warning not in findings(after, pickup_place=Place())
    with pytest.raises(ValueError):
        findings(after.replace(tzinfo=None))
