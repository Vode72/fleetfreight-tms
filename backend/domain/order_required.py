"""The fields an order needs for its confirmation with the present choices (D130, D143, D149).
Pure domain module.

There is no second list of rules: an order with only its choices filled in goes through
`validate_for_confirmation`, and what it reports missing is what the form marks as required. The
choices are the values that decide what else is needed: the order type, the load type, the
delivery time type, each line's pallet type, an ADR row's exemption and whether the payer wants a
PO number.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from domain.load_metrics import LineLoad
from domain.order_validation import (
    DangerousGoodInput,
    Finding,
    FindingCode,
    LineInput,
    OrderInput,
    Window,
    validate_for_confirmation,
)
from domain.orders import LoadType, OrderType, PalletType
from domain.time_types import TimeBound, TimeType

# The findings that mean "a value is missing", and the fields to fill in. `{path}` is the
# finding's own path, which is the field when nothing else is said. A line's size is one of
# several fields (dimensions, LDM or volume), so it is named `size`.
OMISSIONS: dict[FindingCode, tuple[str, ...]] = {
    FindingCode.MISSING_LOAD_TYPE: ("{path}",),
    FindingCode.MISSING_PICKUP_LOCATION: ("pickup_location_id",),
    FindingCode.MISSING_PICKUP_EARLIEST: ("{path}_date",),
    FindingCode.MISSING_PICKUP_LATEST: ("{path}_date",),
    FindingCode.MISSING_DELIVERY_LOCATION: ("delivery_location_id",),
    FindingCode.MISSING_DELIVERY_EARLIEST: ("{path}_date",),
    FindingCode.MISSING_DELIVERY_LATEST: ("{path}_date",),
    FindingCode.TERMIN_NEEDS_CLOCK_TIME: ("{path}.latest_time",),
    FindingCode.MISSING_DELIVERY_TIME_TYPE: ("{path}",),
    FindingCode.NO_GOODS_LINES: ("{path}",),
    FindingCode.MISSING_PAYER: ("{path}",),
    FindingCode.MISSING_PO_NUMBER: ("{path}",),
    FindingCode.MISSING_DEPARTMENT: ("{path}",),
    FindingCode.NO_DEPARTMENTS: ("{path}",),
    FindingCode.MISSING_LINE_WEIGHT: ("{path}",),
    FindingCode.MISSING_LINE_DESCRIPTION: ("{path}",),
    FindingCode.MISSING_LINE_PACKAGE: ("{path}",),
    FindingCode.MISSING_LINE_SIZE: ("{path}.size",),
    FindingCode.MISSING_LINE_QUANTITY: ("{path}",),
    FindingCode.DG_UN_MISSING: ("{path}",),
    FindingCode.DG_NAME_MISSING: ("{path}",),
    FindingCode.DG_CLASS_MISSING: ("{path}",),
    FindingCode.DG_PACKAGES_MISSING: ("{path}.package_count", "{path}.package_type"),
    FindingCode.DG_QUANTITY_MISSING: ("{path}.quantity", "{path}.quantity_unit"),
    FindingCode.DG_CATEGORY_MISSING: ("{path}",),
}

# Any day: only whether a clock time is missing is read from it.
_DAY = date(2026, 1, 1)


@dataclass(frozen=True)
class DangerousGoodChoice:
    limited_quantity: bool = False
    excepted_quantity: bool = False


@dataclass(frozen=True)
class OrderChoices:
    order_type: OrderType = OrderType.GOODS
    load_type: LoadType | None = None
    delivery_time_type: TimeType | None = None
    # The payer's requirement, or the orderer's while there is no payer (D138).
    po_required: bool = False
    # One per goods line.
    pallet_types: Sequence[PalletType | None] = ()
    dangerous_goods: Sequence[DangerousGoodChoice] = ()


def omitted_fields(finding: Finding) -> tuple[str, ...]:
    """The fields whose filling in answers the finding; none when nothing is missing."""
    return tuple(field.format(path=finding.path or "") for field in OMISSIONS.get(finding.code, ()))


def required_fields(choices: OrderChoices) -> list[str]:
    """The paths of the fields the confirmation requires, whether or not they are filled in.
    The orderer is needed even for a draft."""

    def lines(quantity: int | None) -> tuple[LineInput, ...]:
        return tuple(
            LineInput(load=LineLoad(quantity=quantity, pallet_type=pallet))
            for pallet in choices.pallet_types
        )

    def missing(order: OrderInput) -> list[str]:
        findings = validate_for_confirmation(order, today=_DAY)
        return [field for finding in findings for field in omitted_fields(finding)]

    empty = OrderInput(
        order_type=choices.order_type,
        customer_po_required=choices.po_required,
        lines=lines(None),
        dangerous_goods=tuple(
            DangerousGoodInput(
                limited_quantity=dg.limited_quantity, excepted_quantity=dg.excepted_quantity
            )
            for dg in choices.dangerous_goods
        ),
    )
    day = TimeBound(_DAY)
    chosen = replace(
        empty,
        load_type=choices.load_type,
        delivery_time_type=choices.delivery_time_type,
        delivery=Window(day, day),
    )
    fields = dict.fromkeys(["customer_id", *missing(empty), *missing(chosen)])
    # A EUR or FIN pallet has its size once it is counted, so a required quantity is enough.
    counted = set(missing(replace(chosen, lines=lines(1))))
    for index in range(len(choices.pallet_types)):
        size = f"lines[{index}].size"
        if size not in counted and f"lines[{index}].quantity" in fields:
            fields.pop(size, None)
    return list(fields)
