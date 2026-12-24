"""The required fields of the order form come from the confirmation's own rule (D149)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from itertools import product
from typing import Any

import pytest

from domain.load_metrics import LineLoad
from domain.order_required import (
    OMISSIONS,
    DangerousGoodChoice,
    OrderChoices,
    omitted_fields,
    required_fields,
)
from domain.order_validation import (
    SEVERITY,
    DangerousGoodInput,
    FindingCode,
    LineInput,
    OrderInput,
    Place,
    Severity,
    Window,
    validate_for_confirmation,
)
from domain.orders import LoadType, OrderType, PalletType
from domain.time_types import TimeBound, TimeType

DAY = TimeBound(date(2026, 12, 30))
WINDOW = Window(DAY, DAY)
FULL_DG = DangerousGoodInput(
    un_number="1263",
    proper_shipping_name="PAINT",
    hazard_class="3",
    packing_group="II",
    package_count=4,
    package_type="Demo drum",
    quantity=Decimal(100),
    quantity_unit="l",
    transport_category=2,
    tunnel_code="(D/E)",
)
CASES = [
    OrderChoices(order_type, load_type, time_type, po, (pallet, None), (dg,))
    for order_type, load_type, time_type, po, pallet, dg in product(
        (OrderType.GOODS, OrderType.WASHING),
        (None, *LoadType),
        (None, *TimeType),
        (False, True),
        (None, *PalletType),
        (DangerousGoodChoice(), DangerousGoodChoice(limited_quantity=True)),
    )
    if order_type is OrderType.GOODS or load_type is None
]


def _empty(choices: OrderChoices) -> OrderInput:
    """The order with only its choices filled in."""
    return OrderInput(
        order_type=choices.order_type,
        load_type=choices.load_type,
        delivery_time_type=choices.delivery_time_type,
        customer_po_required=choices.po_required,
        lines=tuple(LineInput(load=LineLoad(pallet_type=p)) for p in choices.pallet_types),
        dangerous_goods=tuple(
            DangerousGoodInput(limited_quantity=dg.limited_quantity)
            for dg in choices.dangerous_goods
        ),
    )


def _full(choices: OrderChoices) -> OrderInput:
    order = _empty(choices)
    return replace(
        order,
        pickup_place=Place(True),
        delivery_place=Place(True),
        pickup=WINDOW,
        delivery=WINDOW,
        payer_set=True,
        po_number="DEMO-PO",
        department_set=True,
        lines=tuple(
            LineInput(
                load=replace(
                    line.load, quantity=2, weight_kg=Decimal(100), declared_ldm=Decimal("0.8")
                ),
                description="Demo goods",
                package_type="box",
            )
            for line in order.lines
        ),
        dangerous_goods=tuple(
            replace(FULL_DG, limited_quantity=dg.limited_quantity) for dg in order.dangerous_goods
        ),
    )


def _omitted(order: OrderInput) -> set[str]:
    findings = validate_for_confirmation(order, today=date(2026, 12, 23))
    return {field for finding in findings for field in omitted_fields(finding)}


def _with[T: Any](row: T, **changes: Any) -> T:
    changed: T = replace(row, **changes)
    return changed


def _incomplete(choices: OrderChoices) -> list[OrderInput]:
    """The empty order, and the full one with one value (or group) missing at a time."""
    full, empty = _full(choices), _empty(choices)
    orders = [empty, _with(empty, delivery=WINDOW), _with(full, lines=())]
    for name in ("pickup_place", "delivery_place", "pickup", "delivery", "payer_set"):
        orders.append(_with(full, **{name: getattr(empty, name)}))
    for name in ("po_number", "department_set", "load_type", "delivery_time_type"):
        orders.append(_with(full, **{name: False if name == "department_set" else None}))
    line, dg = full.lines[0], full.dangerous_goods[0]
    for name in ("quantity", "weight_kg", "declared_ldm"):
        load = _with(line.load, **{name: None})
        orders.append(_with(full, lines=(_with(line, load=load), full.lines[1])))
    nothing = _with(line.load, quantity=None, declared_ldm=None)
    orders.append(_with(full, lines=(_with(line, load=nothing), full.lines[1])))
    for name in ("description", "package_type"):
        orders.append(_with(full, lines=(_with(line, **{name: None}), full.lines[1])))
    for name in DangerousGoodInput.__dataclass_fields__:
        if name not in ("subsidiary_hazards", "limited_quantity", "excepted_quantity"):
            orders.append(_with(full, dangerous_goods=(_with(dg, **{name: None}),)))
    return orders


@pytest.mark.parametrize("order_type", [OrderType.GOODS, OrderType.WASHING])
def test_every_omission_of_the_confirmation_is_a_required_field(order_type: OrderType) -> None:
    for choices in (c for c in CASES if c.order_type is order_type):
        required = set(required_fields(choices))
        for order in _incomplete(choices):
            shown = required
            if order.load_type is None or order.delivery_time_type is None or not order.lines:
                # another choice, so the form asks again
                shown = set(
                    required_fields(
                        replace(
                            choices,
                            load_type=order.load_type,
                            delivery_time_type=order.delivery_time_type,
                            pallet_types=tuple(line.load.pallet_type for line in order.lines),
                        )
                    )
                )
            missing = _omitted(order)
            # an uncounted EUR or FIN pallet: counting it gives the size too
            counted = {
                f"lines[{i}].size"
                for i, line in enumerate(order.lines)
                if line.load.pallet_type in (PalletType.EUR, PalletType.FIN)
                and line.load.quantity is None
                and f"lines[{i}].quantity" in shown
            }
            assert missing - counted <= shown, (choices, missing - shown)


def test_an_order_with_the_required_fields_has_no_omission() -> None:
    for choices in CASES:
        full = _full(choices)
        at = _omitted(full)
        expected = set()
        if choices.load_type is None and choices.order_type is OrderType.GOODS:
            expected.add("load_type")
        if choices.delivery_time_type is None:
            expected.add("delivery_time_type")
        if choices.delivery_time_type is TimeType.TERMIN:
            expected.add("delivery.latest_time")
        assert at == expected, choices


def test_every_missing_code_that_blocks_is_an_omission() -> None:
    """A new required value must be named here too, or the form would not mark it."""
    not_a_gap = {
        # structure, not a missing value: refused already at the save
        "temperature_empty",
        "text_blank",
    }
    named = {
        code
        for code in FindingCode
        if SEVERITY[code] is Severity.BLOCKING
        and (
            code.startswith(("missing_", "no_"))
            or code.endswith(("_missing", "_empty", "_needs_clock_time"))
        )
        and code.value not in not_a_gap
    }
    assert named == set(OMISSIONS)


def test_the_choices_decide_what_is_required() -> None:
    def goods(**kw: object) -> set[str]:
        choices = OrderChoices(load_type=LoadType.PTL, pallet_types=(None,))
        return set(required_fields(replace(choices, **kw)))  # type: ignore[arg-type]

    line = {"weight_kg", "description", "package_type", "size", "quantity"}
    assert {f"lines[0].{name}" for name in line} <= goods()
    # a EUR pallet is a package with a known footprint; a full load needs no count, but a size
    eur = goods(pallet_types=(PalletType.EUR,))
    assert not {"lines[0].package_type", "lines[0].size"} & eur and "lines[0].quantity" in eur
    ftl = goods(pallet_types=(PalletType.EUR,), load_type=LoadType.FTL)
    assert "lines[0].quantity" not in ftl and "lines[0].size" in ftl
    assert "delivery.latest_time" not in goods(delivery_time_type=TimeType.FIX)
    assert "delivery.latest_time" in goods(delivery_time_type=TimeType.TERMIN)
    assert "po_number" not in goods() and "po_number" in goods(po_required=True)
    assert "lines" in goods(pallet_types=()) and "lines" not in goods()
    adr = goods(dangerous_goods=(DangerousGoodChoice(), DangerousGoodChoice(True)))
    assert "dangerous_goods[0].transport_category" in adr
    assert "dangerous_goods[1].transport_category" not in adr
    assert {"dangerous_goods[1].package_count", "dangerous_goods[1].quantity_unit"} <= adr
    # an internal drive has no goods
    washing = goods(order_type=OrderType.WASHING, load_type=None, pallet_types=())
    assert "load_type" not in washing and "lines" not in washing
    assert {"customer_id", "pickup_location_id", "pickup.earliest_date"} <= washing
