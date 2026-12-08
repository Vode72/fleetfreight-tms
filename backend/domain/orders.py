"""Order vocabulary: the allowed values and the shape rules of order rows (D22, D36, D37, D40,
D44, D54, D56, D121, D124, D130, D132). Pure domain module.

The allowed values are stored in the database (CHECK constraints in db/models.py and the
migration); tests/test_domain_orders.py keeps both in step. Behaviour lives in the other order
modules: `order_states`, `load_metrics`, `order_validation`, `payer`, `order_codes`.
"""

import re
from enum import StrEnum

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
    """Who pays the freight on the transport document (D130)."""

    PREPAID = "prepaid"
    COLLECT = "collect"


class Incoterm(StrEnum):
    """Incoterms 2020 rules (D130)."""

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
    """High-risk goods groups (D121, D132); `goods_category` stays as it is because e.g. alcohol
    is also food in D110's rules."""

    ALCOHOL = "alcohol"
    TOBACCO = "tobacco"
    ELECTRONICS = "electronics"
    PHARMACEUTICALS = "pharmaceuticals"
    VALUABLES = "valuables"


class InstructionVisibility(StrEnum):
    """Pickup and delivery instructions (T24): internal only, or also on the printout."""

    INTERNAL = "internal"
    PRINT = "print"


class PayerSource(StrEnum):
    """Whether the payer was derived from the terms or set by hand (D130)."""

    DERIVED = "derived"
    MANUAL = "manual"


class PalletType(StrEnum):
    """Pallet type of an order line until a `pallet_types` register exists (D132)."""

    EUR = "EUR"
    FIN = "FIN"
    # Any other pallet or package: the footprint comes from the dimensions or a declared LDM.
    OTHER = "OTHER"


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
