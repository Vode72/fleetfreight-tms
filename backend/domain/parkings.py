"""Secure truck parking search (D114, part 1). Pure domain module (CLAUDE.md, rule 6).

The API loads parking areas and hands them here as plain values; everything that decides
whether an area matches a search lives in this module so it can be tested without a database.

Rules (D114):
- Certificates: "at least level X" per scheme (EU SSPA bronze < silver < gold < platinum;
  TAPA PSR level 1 is the highest). With both schemes asked, either one is enough and the result
  says which ones held. A certificate must hold on every day of the stop (`start`..`end`, both
  inclusive, D67); a period without an end holds until further notice. Back-to-back periods of
  one scheme may together cover the stop (a renewal), each at the asked level or higher.
- Unknown is not "no": a filter whose value is not recorded (NULL) does not match, and the
  search reports how many areas were left out only because of missing data.
- Distance is as the crow flies (haversine). Across the sea it can mislead (Helsinki-Lübeck),
  so the UI labels it; road routing comes later (D101).
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from domain.locations import (
    LEVELS_BY_SCHEME,
    ParkingCertificationLevel,
    ParkingCertificationScheme,
    ParkingService,
)

EARTH_RADIUS_KM = Decimal("6371.0088")  # mean Earth radius (IUGG)
MAX_RADIUS_KM = 2000
# A stop longer than this is not a parking stop; it keeps the per-day check cheap.
MAX_STOP_DAYS = 14

_L = ParkingCertificationLevel
# Higher rank = stronger certificate, comparable within one scheme only.
_RANK: dict[ParkingCertificationLevel, int] = {
    _L.BRONZE: 1,
    _L.SILVER: 2,
    _L.GOLD: 3,
    _L.PLATINUM: 4,
    # TAPA PSR: level 1 is the highest.
    _L.LEVEL_3: 1,
    _L.LEVEL_2: 2,
    _L.LEVEL_1: 3,
}


def level_rank(scheme: ParkingCertificationScheme, level: ParkingCertificationLevel) -> int:
    if level not in LEVELS_BY_SCHEME[scheme]:
        raise ValueError(f"level {level.value} does not belong to scheme {scheme.value}")
    return _RANK[level]


def haversine_km(lat1: Decimal, lon1: Decimal, lat2: Decimal, lon2: Decimal) -> Decimal:
    """Great-circle distance in km, rounded to 0.1 km (not money: float trigonometry is fine)."""
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp = p2 - p1
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    c = 2 * math.asin(min(1.0, math.sqrt(a)))
    km = Decimal(repr(c)) * EARTH_RADIUS_KM
    return km.quantize(Decimal("0.1"), ROUND_HALF_UP)


def bounding_box(
    lat: Decimal, lon: Decimal, radius_km: Decimal
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """A box that surely contains the circle, for a cheap database prefilter.

    Returns (min_lat, max_lat, min_lon, max_lon). Near the poles or across the antimeridian the
    longitude range opens to the whole globe; the exact haversine check follows anyway.
    """
    dlat = Decimal(repr(math.degrees(float(radius_km / EARTH_RADIUS_KM)))) + Decimal("0.01")
    min_lat, max_lat = max(Decimal(-90), lat - dlat), min(Decimal(90), lat + dlat)
    cos_lat = math.cos(math.radians(float(max(abs(min_lat), abs(max_lat)))))
    if cos_lat < 0.01:
        return min_lat, max_lat, Decimal(-180), Decimal(180)
    dlon = dlat / Decimal(repr(cos_lat))
    if lon - dlon < -180 or lon + dlon > 180:
        return min_lat, max_lat, Decimal(-180), Decimal(180)
    return min_lat, max_lat, lon - dlon, lon + dlon


def stop_days(start: date, end: date | None) -> tuple[date, date]:
    """Validate the stop period: `end` defaults to `start`, and the stop is at most 14 days."""
    last = end or start
    if last < start:
        raise ValueError("the stop cannot end before it starts")
    if (last - start).days + 1 > MAX_STOP_DAYS:
        raise ValueError(f"a parking stop is at most {MAX_STOP_DAYS} days")
    return start, last


@dataclass(frozen=True)
class CertificatePeriod:
    scheme: ParkingCertificationScheme
    level: ParkingCertificationLevel
    valid_from: date
    valid_until: date | None  # None = until further notice

    def holds_on(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_until is None or day <= self.valid_until)


def scheme_level_through(
    periods: Iterable[CertificatePeriod],
    scheme: ParkingCertificationScheme,
    start: date,
    end: date,
) -> ParkingCertificationLevel | None:
    """The weakest level of `scheme` that holds on every day of the stop, or None.

    A gap on any day (e.g. between an expired period and its renewal) means not certified.
    """
    own = [p for p in periods if p.scheme is scheme]
    weakest: ParkingCertificationLevel | None = None
    day = start
    while day <= end:
        today = [p.level for p in own if p.holds_on(day)]
        if not today:
            return None
        best = max(today, key=lambda lv: level_rank(scheme, lv))
        if weakest is None or level_rank(scheme, best) < level_rank(scheme, weakest):
            weakest = best
        day += timedelta(days=1)
    return weakest


class Match(StrEnum):
    YES = "yes"
    NO = "no"
    # Left out only because a value the filter needs is not recorded.
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ParkingFacts:
    """What a search knows about one parking area (NULL = not recorded)."""

    spaces: int | None
    reefer_plug_count: int | None
    trailer_drop_allowed: bool | None
    adr_vehicles_allowed: bool | None
    booking_possible: bool
    services: frozenset[ParkingService]
    certificates: Sequence[CertificatePeriod] = ()


@dataclass(frozen=True)
class ParkingCriteria:
    eu_sspa_min: ParkingCertificationLevel | None = None
    tapa_psr_min: ParkingCertificationLevel | None = None
    services: frozenset[ParkingService] = field(default_factory=frozenset)
    min_reefer_plugs: int | None = None
    min_spaces: int | None = None
    trailer_drop: bool = False
    adr: bool = False
    bookable: bool = False

    def __post_init__(self) -> None:
        if self.eu_sspa_min is not None:
            level_rank(ParkingCertificationScheme.EU_SSPA, self.eu_sspa_min)
        if self.tapa_psr_min is not None:
            level_rank(ParkingCertificationScheme.TAPA_PSR, self.tapa_psr_min)
        for value in (self.min_reefer_plugs, self.min_spaces):
            if value is not None and value < 1:
                raise ValueError("a minimum count must be at least 1")


@dataclass(frozen=True)
class Evaluation:
    match: Match
    # Schemes that met the asked minimum on every day of the stop (D114: either one is enough).
    matched_schemes: tuple[ParkingCertificationScheme, ...] = ()
    # Weakest level per scheme held on every day of the stop, asked or not (shown on the card).
    levels: dict[ParkingCertificationScheme, ParkingCertificationLevel] = field(
        default_factory=dict
    )


def _at_least(value: int | None, minimum: int | None) -> Match:
    if minimum is None:
        return Match.YES
    if value is None:
        return Match.UNKNOWN
    return Match.YES if value >= minimum else Match.NO


def _flag(value: bool | None, asked: bool) -> Match:
    if not asked:
        return Match.YES
    if value is None:
        return Match.UNKNOWN
    return Match.YES if value else Match.NO


def evaluate(facts: ParkingFacts, criteria: ParkingCriteria, start: date, end: date) -> Evaluation:
    """Whether one parking area matches. NO wins over UNKNOWN: an area that surely fails one
    filter is not counted as "left out for missing data"."""
    levels: dict[ParkingCertificationScheme, ParkingCertificationLevel] = {}
    for scheme in ParkingCertificationScheme:
        level = scheme_level_through(facts.certificates, scheme, start, end)
        if level is not None:
            levels[scheme] = level

    asked = {
        ParkingCertificationScheme.EU_SSPA: criteria.eu_sspa_min,
        ParkingCertificationScheme.TAPA_PSR: criteria.tapa_psr_min,
    }
    matched = tuple(
        scheme
        for scheme, minimum in asked.items()
        if minimum is not None
        and scheme in levels
        and level_rank(scheme, levels[scheme]) >= level_rank(scheme, minimum)
    )
    results = [
        Match.YES if not any(asked.values()) or matched else Match.NO,
        Match.YES if criteria.services <= facts.services else Match.NO,
        _at_least(facts.reefer_plug_count, criteria.min_reefer_plugs),
        _at_least(facts.spaces, criteria.min_spaces),
        _flag(facts.trailer_drop_allowed, criteria.trailer_drop),
        _flag(facts.adr_vehicles_allowed, criteria.adr),
        _flag(facts.booking_possible, criteria.bookable),
    ]
    if Match.NO in results:
        outcome = Match.NO
    elif Match.UNKNOWN in results:
        outcome = Match.UNKNOWN
    else:
        outcome = Match.YES
    return Evaluation(outcome, matched, levels)
