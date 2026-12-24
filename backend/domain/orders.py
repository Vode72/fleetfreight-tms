"""Order vocabulary: the allowed values and the shape rules of order rows (D22, D36, D37, D40,
D44, D54, D56, D121, D124, D130, D135). Pure domain module.

The allowed values are stored in the database (CHECK constraints in db/models.py and the
migration); tests/test_domain_orders.py keeps both in step. Behaviour lives in the other order
modules: `order_states`, `load_metrics`, `order_validation`, `payer`, `order_codes`.
"""

import re
from datetime import date, time
from enum import StrEnum
from typing import Any

from domain.lines import ADR_CLASSES


class OrderType(StrEnum):
    """Every drive is an order (D54); only goods orders carry a load type and goods lines."""

    GOODS = "goods"
    EMPTY_LOAD_UNIT = "empty_load_unit"
    MAINTENANCE = "maintenance"
    WASHING = "washing"
    INSPECTION = "inspection"
    TRANSFER = "transfer"


class LoadType(StrEnum):
    """D37: full load, part load and groupage."""

    FTL = "FTL"
    PTL = "PTL"
    LTL = "LTL"


class OrderSource(StrEnum):
    """Where the order came from (D124). A copy stays `manual` (D130)."""

    MANUAL = "manual"
    TEMPLATE = "template"
    EMAIL = "email"
    AGENT = "agent"
    EDI = "edi"


class FreightTerms(StrEnum):
    """Who pays the freight on the transport document: derived from the final payer and never
    stored (D140, refined 21.12.2026: `payer.freight_terms_for`)."""

    PREPAID = "prepaid"
    COLLECT = "collect"
    THIRD_PARTY = "third_party"


class Incoterm(StrEnum):
    """Incoterms 2020 rules (D130, D140): `orders.incoterm_code`."""

    EXW = "EXW"
    FCA = "FCA"
    FAS = "FAS"
    FOB = "FOB"
    CFR = "CFR"
    CIF = "CIF"
    CPT = "CPT"
    CIP = "CIP"
    DAP = "DAP"
    DPU = "DPU"
    DDP = "DDP"


class GoodsCategory(StrEnum):
    """Kind of goods (D56, D110): food and feed carry their own rules next to ADR."""

    FOOD = "food"
    FEED = "feed"
    MEDICINE = "medicine"
    CHEMICAL = "chemical"
    GENERAL = "general"


class HighValueCategory(StrEnum):
    """High-risk goods groups (D121, D135); `goods_category` stays as it is because e.g. alcohol
    is also food in D110's rules."""

    ALCOHOL = "alcohol"
    TOBACCO = "tobacco"
    ELECTRONICS = "electronics"
    PHARMACEUTICALS = "pharmaceuticals"
    VALUABLES = "valuables"


class InstructionVisibility(StrEnum):
    """Pickup and delivery instructions (T24): internal only, or also on the printout. A new
    order starts with `print` (D99, 22.12.2026)."""

    INTERNAL = "internal"
    PRINT = "print"


class PayerSource(StrEnum):
    """Which rule the stored payer follows, or that it was set by hand (D140, `domain.payer`)."""

    INCOTERM = "incoterm"
    ORDER_RULE = "order_rule"
    MANUAL = "manual"


# The only Incoterms version for now (D140): the codes are the 2020 rules.
INCOTERM_VERSIONS: tuple[str, ...] = ("2020",)


class PalletType(StrEnum):
    """Pallet type of an order line until a `pallet_types` register exists (D135)."""

    EUR = "EUR"
    FIN = "FIN"
    # Any other pallet or package: the footprint comes from the dimensions or a declared LDM.
    OTHER = "OTHER"


class PackageType(StrEnum):
    """What a goods line is packed in (D143, D149), chosen from a list; the text itself is stored.
    A line may still have a free text from before the list. An ADR row's package type is a
    free text: it follows the dangerous goods document."""

    PALLET = "pallet"
    BOX = "box"
    WOODEN_BOX = "wooden_box"
    BUNDLE = "bundle"
    ROLL = "roll"
    DRUM = "drum"
    IBC = "ibc"
    BIG_BAG = "big_bag"
    SACK = "sack"
    ROLL_CONTAINER = "roll_container"
    # An unpacked piece, e.g. a machine.
    PIECE = "piece"
    OTHER = "other"


def is_package_type(value: str) -> bool:
    return value in {p.value for p in PackageType}


class PackingGroup(StrEnum):
    """ADR packing group (D44)."""

    I = "I"  # noqa: E741  (the roman numeral is the ADR name)
    II = "II"
    III = "III"


class DangerousQuantityUnit(StrEnum):
    """Unit of a dangerous goods line quantity: net mass or volume."""

    KG = "kg"
    L = "l"


# D44, D46: transport category 0-4 of ADR 1.1.3.6.
TRANSPORT_CATEGORIES: tuple[int, ...] = (0, 1, 2, 3, 4)

# Shape patterns shared by the database CHECKs and the validators, so they cannot drift apart.
UN_NUMBER_PATTERN = r"^[0-9]{4}$"
CURRENCY_PATTERN = r"^[A-Z]{3}$"
# The migration repeats these (it is frozen); tests keep them identical.
PATTERNS: tuple[str, ...] = (UN_NUMBER_PATTERN, CURRENCY_PATTERN)


def is_valid_un_number(value: str) -> bool:
    return re.fullmatch(UN_NUMBER_PATTERN, value) is not None


def is_valid_adr_class(value: str) -> bool:
    """Class 1 is a valid value in the database; D110 stops it at confirmation."""
    return value in ADR_CLASSES


# The original values kept at confirmation (`orders.confirmed_snapshot`, T7, D138): what the
# history compares later changes of the agreed transport against. The order columns first, then
# the temperature limits and the values derived from the rows at confirmation. No references, PO
# or notes (they belong to one shipment and change freely); the price gets a snapshot of its own
# in phase 3.
CONFIRMED_SNAPSHOT_FIELDS: tuple[str, ...] = (
    "order_type",
    "customer_id",
    "shipper_customer_id",
    "consignee_customer_id",
    "load_type",
    "payer_customer_id",
    "payer_party_customer_id",
    "department_id",
    "pickup_location_id",
    "pickup_earliest_date",
    "pickup_earliest_time",
    "pickup_latest_date",
    "pickup_latest_time",
    "delivery_location_id",
    "delivery_earliest_date",
    "delivery_earliest_time",
    "delivery_latest_date",
    "delivery_latest_time",
    "delivery_time_type",
    "goods_category",
    "incoterm_code",
    "incoterm_place",
    "declared_value_cents",
    "declared_value_currency",
    "high_value_category",
)
# From `temperature_requirements` (None without a requirement).
CONFIRMED_SNAPSHOT_TEMPERATURE_FIELDS: tuple[str, ...] = ("temp_min_c", "temp_max_c")
# Derived at confirmation: whether the order has dangerous goods rows, and the load totals of
# `load_metrics` (package count, actual and chargeable weight, LDM, m3, pallet places).
CONFIRMED_SNAPSHOT_DERIVED_FIELDS: tuple[str, ...] = (
    "has_dg",
    "total_quantity",
    "actual_weight_kg",
    "chargeable_weight_kg",
    "ldm",
    "volume_m3",
    "pallet_places",
)


# Fields a copy does not take over (D138): the state and its traces, the links to other orders,
# and what belongs to one shipment only (the windows and the references). Holds are rows of their
# own and never copied either.
NOT_COPIED_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "order_code",
        "status",
        "source",
        "quote_valid_until",
        "confirmed_at",
        "confirmed_by",
        "confirmed_snapshot",
        "cancel_reason",
        "reject_reason",
        "caused_by_order_id",
        "copied_from_order_id",
        "split_from_order_id",
        "pickup_earliest_date",
        "pickup_earliest_time",
        "pickup_latest_date",
        "pickup_latest_time",
        "delivery_earliest_date",
        "delivery_earliest_time",
        "delivery_latest_date",
        "delivery_latest_time",
        "customer_reference",
        "po_number",
        "pickup_reference",
        "delivery_reference",
        "created_by",
        "created_at",
        "updated_by",
        "updated_at",
    }
)


def one_day_window(
    stop: str,
    date: date | None,
    earliest_time: time | None = None,
    latest_time: time | None = None,
) -> dict[str, Any]:
    """The window fields of a copy (D138): the day given is both Earliest and Latest, also when
    the source's window was several days long."""
    return {
        f"{stop}_earliest_date": date,
        f"{stop}_earliest_time": earliest_time,
        f"{stop}_latest_date": date,
        f"{stop}_latest_time": latest_time,
    }
