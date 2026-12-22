"""Load metrics of an order: LDM, volume, pallet places, chargeable weight and the load type
suggestion (D37, D40, D130, D135). Pure domain module.

Nothing here is stored: the metrics are computed when an order is read, because the factors
become tariff-specific in phase 3 (T18). The factors and limits are parameters; the defaults are
the demo values of D40 (1 LDM = 1 850 kg, 1 m3 = 333 kg, 1 pallet place = 740 kg; LTL up to
2.4 LDM and 2 500 kg, PTL up to 10 LDM and 15 000 kg).

Per line (a line holds `quantity` identical packages; the weight is the line's gross weight,
the dimensions are per package in centimetres):

- LDM: a declared LDM overrides the computed value (e.g. an FTL without dimensions). Otherwise
  quantity x length x width / 2.4 m from the dimensions, else the standard footprint of the
  pallet type (EUR 1.2 x 0.8 m = 0.4 LDM, FIN 1.2 x 1.0 m = 0.5 LDM). A stackable line (D136)
  stacks two high: floor places = ceil(quantity / 2), so 3 stackable EUR pallets take 2 places =
  0.8 LDM. A declared LDM is taken as it is, never halved.
- Volume: the line's `volume_m3` (a line total), else quantity x length x width x height.
- Pallet places: declared places override; otherwise one place per EUR or FIN pallet (OTHER has
  no standard place); a stackable line takes ceil(quantity / 2) places (D136).
- Chargeable weight (rahdituspaino) is the greatest of the actual weight, LDM x factor,
  m3 x factor and places x factor (D135). The values that cannot be computed are left out.

Load type suggestion (D40, D135): LTL when both LDM <= 2.4 and the actual weight <= 2 500 kg, PTL
when both are within 10 LDM and 15 000 kg, else FTL; the next type up as soon as either limit
is exceeded. The weight compared is the actual weight, not the chargeable one. With neither
LDM nor weight known there is no suggestion. The system suggests, the dispatcher decides (rule 8).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from domain.orders import LoadType, PalletType

LDM_WIDTH_M = Decimal("2.4")
# D143: a declared LDM differs clearly from the computed one when the difference is more than
# both of these: a share of the computed value and a number of loading metres.
LDM_DEVIATION_SHARE = Decimal("0.20")
LDM_DEVIATION_MIN_LDM = Decimal("0.5")
_TWO_PLACES = Decimal("0.01")
_THREE_PLACES = Decimal("0.001")
_CM_PER_M = Decimal(100)

# Standard footprints (length x width in metres) of the pallet types.
PALLET_FOOTPRINT_M: dict[PalletType, tuple[Decimal, Decimal]] = {
    PalletType.EUR: (Decimal("1.2"), Decimal("0.8")),
    PalletType.FIN: (Decimal("1.2"), Decimal("1.0")),
}


@dataclass(frozen=True)
class LoadFactors:
    """Chargeable weight factors (D40, D135): the demo values, overridable per tariff."""

    kg_per_ldm: Decimal = Decimal(1850)
    kg_per_m3: Decimal = Decimal(333)
    kg_per_pallet_place: Decimal = Decimal(740)

    def __post_init__(self) -> None:
        if min(self.kg_per_ldm, self.kg_per_m3, self.kg_per_pallet_place) <= 0:
            raise ValueError("load factors must be positive")


@dataclass(frozen=True)
class LoadTypeLimits:
    """Load type limits (D40): LTL and PTL each by LDM and by actual weight."""

    ltl_max_ldm: Decimal = Decimal("2.4")
    ltl_max_kg: Decimal = Decimal(2500)
    ptl_max_ldm: Decimal = Decimal(10)
    ptl_max_kg: Decimal = Decimal(15000)

    def __post_init__(self) -> None:
        if self.ltl_max_ldm > self.ptl_max_ldm or self.ltl_max_kg > self.ptl_max_kg:
            raise ValueError("the LTL limits must not exceed the PTL limits")


@dataclass(frozen=True)
class LineLoad:
    """What the metrics read from an order line; every value is optional (a draft is partial).

    Values are not checked here (an invalid line must not crash validation): see
    `non_positive_fields`."""

    quantity: int | None = None
    pallet_type: PalletType | None = None
    length_cm: int | None = None
    width_cm: int | None = None
    height_cm: int | None = None
    weight_kg: Decimal | None = None
    volume_m3: Decimal | None = None
    stackable: bool = False
    declared_ldm: Decimal | None = None
    declared_pallet_places: int | None = None


# The values that must be positive when given (the CHECK constraints of `order_lines`).
POSITIVE_FIELDS: tuple[str, ...] = (
    "quantity",
    "length_cm",
    "width_cm",
    "height_cm",
    "weight_kg",
    "volume_m3",
    "declared_ldm",
    "declared_pallet_places",
)


def non_positive_fields(line: LineLoad) -> list[str]:
    """Names of the given values that are zero or negative. A line is never refused at
    construction: validation reports these as findings and the metrics stay computable."""
    return [
        name
        for name in POSITIVE_FIELDS
        if (value := getattr(line, name)) is not None and value <= 0
    ]


def _floor_places(quantity: int, stackable: bool) -> int:
    """Floor places of `quantity` packages: a stackable line stacks two high, rounded up (D136)."""
    return math.ceil(quantity / 2) if stackable else quantity


def line_ldm(line: LineLoad) -> Decimal | None:
    """Loading metres of a line, unrounded; None without a declaration or a known footprint."""
    if line.declared_ldm is not None:
        return line.declared_ldm
    return computed_line_ldm(line)


def computed_line_ldm(line: LineLoad) -> Decimal | None:
    """Loading metres from the dimensions or the pallet type, whatever is declared; a stackable
    line stacks two high (D136)."""
    if line.quantity is None:
        return None
    if line.length_cm is not None and line.width_cm is not None:
        footprint = (Decimal(line.length_cm) / _CM_PER_M) * (Decimal(line.width_cm) / _CM_PER_M)
        floor_ldm = footprint / LDM_WIDTH_M
    elif line.pallet_type in PALLET_FOOTPRINT_M:
        length, width = PALLET_FOOTPRINT_M[line.pallet_type]
        floor_ldm = length * width / LDM_WIDTH_M
    else:
        return None
    return floor_ldm * _floor_places(line.quantity, line.stackable)


def ldm_deviation(line: LineLoad, load_type: LoadType | None) -> tuple[Decimal, Decimal] | None:
    """The declared and the computed LDM (to 0.01) when they differ clearly (D143), else None.

    An FTL is compared only downwards: declaring the whole trailer (13.6) for a smaller load is
    ordinary there.
    """
    declared, computed = line.declared_ldm, computed_line_ldm(line)
    if declared is None or computed is None or declared <= 0 or computed <= 0:
        return None
    if load_type is LoadType.FTL and declared > computed:
        return None
    difference = abs(declared - computed)
    if difference <= LDM_DEVIATION_MIN_LDM or difference <= computed * LDM_DEVIATION_SHARE:
        return None
    return (
        declared.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP),
        computed.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP),
    )


def line_volume_m3(line: LineLoad) -> Decimal | None:
    if line.volume_m3 is not None:
        return line.volume_m3
    if (
        line.quantity is not None
        and line.length_cm is not None
        and line.width_cm is not None
        and line.height_cm is not None
    ):
        cubic_cm = Decimal(line.length_cm) * line.width_cm * line.height_cm * line.quantity
        return cubic_cm / (_CM_PER_M**3)
    return None


def line_pallet_places(line: LineLoad) -> int | None:
    if line.declared_pallet_places is not None:
        return line.declared_pallet_places
    if line.quantity is None or line.pallet_type not in PALLET_FOOTPRINT_M:
        return None
    return _floor_places(line.quantity, line.stackable)


@dataclass(frozen=True)
class LoadMetrics:
    """Order totals. A value is None when no line could give it."""

    actual_weight_kg: Decimal | None
    ldm: Decimal | None
    volume_m3: Decimal | None
    pallet_places: int | None
    chargeable_weight_kg: Decimal | None
    # Lines that lacked a value, so the totals understate the load (a warning for the user).
    lines_without_weight: int
    lines_without_ldm: int


def _sum(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, Decimal(0)) if values else None


def compute_metrics(lines: Sequence[LineLoad], factors: LoadFactors | None = None) -> LoadMetrics:
    """Totals of an order's lines and the chargeable weight, ROUND_HALF_UP: LDM to 0.01, volume
    to 0.001 m3 and weights to 0.01 kg."""
    factors = factors or LoadFactors()
    weights = [w for line in lines if (w := line.weight_kg) is not None]
    ldms = [v for line in lines if (v := line_ldm(line)) is not None]
    volumes = [v for line in lines if (v := line_volume_m3(line)) is not None]
    places_list = [p for line in lines if (p := line_pallet_places(line)) is not None]

    actual = _sum(weights)
    ldm = _sum(ldms)
    volume = _sum(volumes)
    places = sum(places_list) if places_list else None

    candidates: list[Decimal] = []
    if actual is not None:
        candidates.append(actual)
    if ldm is not None:
        candidates.append(ldm * factors.kg_per_ldm)
    if volume is not None:
        candidates.append(volume * factors.kg_per_m3)
    if places is not None:
        candidates.append(Decimal(places) * factors.kg_per_pallet_place)
    chargeable = (
        max(candidates).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP) if candidates else None
    )

    return LoadMetrics(
        actual_weight_kg=actual.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
        if actual is not None
        else None,
        ldm=ldm.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP) if ldm is not None else None,
        volume_m3=(
            volume.quantize(_THREE_PLACES, rounding=ROUND_HALF_UP) if volume is not None else None
        ),
        pallet_places=places,
        chargeable_weight_kg=chargeable,
        lines_without_weight=sum(1 for line in lines if line.weight_kg is None),
        lines_without_ldm=sum(1 for line in lines if line_ldm(line) is None),
    )


def suggest_load_type(
    ldm: Decimal | None,
    actual_weight_kg: Decimal | None,
    limits: LoadTypeLimits | None = None,
) -> LoadType | None:
    """The smallest load type whose LDM and weight limits both hold (D40, D135).

    Pass the totals as computed (LDM rounded to 0.01); the limits are inclusive. None when
    neither value is known.
    """
    limits = limits or LoadTypeLimits()
    if ldm is None and actual_weight_kg is None:
        return None
    ldm_value = ldm if ldm is not None else Decimal(0)
    weight_value = actual_weight_kg if actual_weight_kg is not None else Decimal(0)
    if ldm_value <= limits.ltl_max_ldm and weight_value <= limits.ltl_max_kg:
        return LoadType.LTL
    if ldm_value <= limits.ptl_max_ldm and weight_value <= limits.ptl_max_kg:
        return LoadType.PTL
    return LoadType.FTL


def total_quantity(lines: Sequence[LineLoad]) -> int | None:
    """The number of packages on the lines (the list's "kpl", D130); None without any quantity."""
    quantities = [line.quantity for line in lines if line.quantity is not None]
    return sum(quantities) if quantities else None
