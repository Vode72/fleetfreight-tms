"""Drive type of a leg and its km (D17, D39, D133, D137). Pure domain module.

The drive type is derived, never entered, and only for road legs; ferry and rail km are kept (CO2)
but are not road km. A load unit is loaded when it carries a goods order; an order for an empty
load unit does not count (D54). The type is derived per load unit (D137): a truck and trailer
combination may have two loaded trips, but the leg's km count once (D55).

The planner may override the type with a reason (e.g. goods on board that are not an order).
Missing km are unknown, not zero.
"""

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from domain.equipment import LoadUnitType
from domain.trip_vocabulary import TravelMode


class DriveType(StrEnum):
    # A truck without a load unit.
    SOLO = "solo"
    # With an empty load unit, a rigid truck's empty fixed body included.
    EMPTY_TRAILER = "empty_trailer"
    LOADED_TRAILER = "loaded_trailer"
    # A rigid truck's own body loaded.
    LOADED_TRUCK = "loaded_truck"


LOADED: frozenset[DriveType] = frozenset({DriveType.LOADED_TRAILER, DriveType.LOADED_TRUCK})


@dataclass(frozen=True)
class CarriedUnit:
    """A load unit that is on the leg, with its trip."""

    trip_id: Hashable
    unit_type: LoadUnitType
    carries_goods: bool


def _loaded_type(unit_type: LoadUnitType) -> DriveType:
    if unit_type is LoadUnitType.TRAILER:
        return DriveType.LOADED_TRAILER
    return DriveType.LOADED_TRUCK


def validate_override(
    mode: TravelMode,
    units: Sequence[CarriedUnit],
    override: DriveType | None,
    reason: str | None,
) -> None:
    """Check an override before saving it: a reason, a road leg and a load unit it can mean."""
    if override is None:
        if reason is not None:
            raise ValueError("a reason belongs to an override")
        return
    if not (reason and reason.strip()):
        raise ValueError("overriding the drive type needs a reason")
    if mode is not TravelMode.ROAD:
        raise ValueError("only a road leg has a drive type")
    if override is DriveType.SOLO:
        raise ValueError("solo is not chosen: it means that no load unit is on the leg")
    if override is DriveType.EMPTY_TRAILER:
        if not units:
            raise ValueError("no load unit is on the leg")
    elif all(_loaded_type(u.unit_type) is not override for u in units):
        raise ValueError(f"no load unit on the leg can be {override.value}")


def unit_drive_types(
    mode: TravelMode, units: Sequence[CarriedUnit], override: DriveType | None = None
) -> dict[Hashable, DriveType]:
    """The drive type for each trip with a load unit on the leg (D137); empty for a solo leg and
    for ferry and rail legs.

    An override to a loaded type concerns the units of that kind, an override to empty all of
    them. An override that no longer fits (the trailer was taken off) has no effect.
    """
    if mode is not TravelMode.ROAD:
        return {}
    types: dict[Hashable, DriveType] = {}
    for unit in units:
        loaded = _loaded_type(unit.unit_type)
        if override is DriveType.EMPTY_TRAILER:
            types[unit.trip_id] = DriveType.EMPTY_TRAILER
        elif unit.carries_goods or override is loaded:
            types[unit.trip_id] = loaded
        else:
            types[unit.trip_id] = DriveType.EMPTY_TRAILER
    return types


class KmGroup(StrEnum):
    """What a leg's km count as; one group per leg, however many trips share it."""

    LOADED = "loaded"
    EMPTY_TRAILER = "empty_trailer"
    SOLO = "solo"
    FERRY = "ferry"
    RAIL = "rail"


def km_group(
    mode: TravelMode,
    units: Sequence[CarriedUnit],
    override: DriveType | None = None,
    *,
    truck_has_body: bool = False,
) -> KmGroup:
    """`truck_has_body`: a rigid truck with its fixed body. Fetching a trailer, it is not solo:
    solo means a truck without any load unit (D133)."""
    if mode is TravelMode.FERRY:
        return KmGroup.FERRY
    if mode is TravelMode.RAIL:
        return KmGroup.RAIL
    types = set(unit_drive_types(mode, units, override).values())
    if not types:
        return KmGroup.EMPTY_TRAILER if truck_has_body else KmGroup.SOLO
    return KmGroup.LOADED if types & LOADED else KmGroup.EMPTY_TRAILER


@dataclass(frozen=True)
class LegKm:
    leg_id: Hashable
    group: KmGroup
    km: Decimal | None


@dataclass(frozen=True)
class KmTotals:
    by_group: dict[KmGroup, Decimal]
    # Legs without km: the totals are then a lower bound, not the truth.
    missing: int

    @property
    def road(self) -> Decimal:
        return self.by_group[KmGroup.LOADED] + self.empty

    @property
    def empty(self) -> Decimal:
        """Empty km = with an empty load unit + solo (D133)."""
        return self.by_group[KmGroup.EMPTY_TRAILER] + self.by_group[KmGroup.SOLO]


def km_totals(legs: Iterable[LegKm]) -> KmTotals:
    """Sum the km by group; a leg listed for several trips counts once (D55)."""
    totals = dict.fromkeys(KmGroup, Decimal(0))
    missing = 0
    for leg in {leg.leg_id: leg for leg in legs}.values():
        if leg.km is None:
            missing += 1
        else:
            totals[leg.group] += leg.km
    return KmTotals(totals, missing)
