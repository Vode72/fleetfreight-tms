"""Secure truck parking search (D114, part 1): read-only, every signed-in role.

The database gives the candidate areas (active parking locations, optionally inside a box
around the search point); `domain.parkings` decides which match. The table holds at most a few
hundred areas, so matching in Python keeps every rule in one tested pure module; a spatial index
comes if the register grows.

Unknown is not "no" (D114): an area left out only because a filtered value is not recorded is
counted in `unknown_count`. Distances are as the crow flies and labelled so in the UI.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext, current_context
from db.models import (
    CargoCrimeCount,
    CargoCrimeReport,
    Location,
    ParkingCertification,
    ParkingDetails,
    RiskArea,
)
from db.session import get_session
from domain.listing import DEFAULT_LIMIT, MAX_LIMIT, MAX_OFFSET
from domain.locations import (
    LocationType,
    ParkingCertificationLevel,
    ParkingCertificationScheme,
    ParkingService,
)
from domain.money import cents_to_decimal
from domain.parkings import (
    MAX_RADIUS_KM,
    CertificatePeriod,
    Evaluation,
    Match,
    ParkingCriteria,
    ParkingFacts,
    bounding_box,
    evaluate,
    haversine_km,
    stop_days,
)
from domain.risks import RiskArea as RiskAreaRule
from domain.risks import country_risk, effective_risk_level

router = APIRouter(tags=["parkings"])

SessionDep = Annotated[Session, Depends(get_session)]
ReaderDep = Annotated[AuthContext, Depends(current_context)]


class CertificateLevel(BaseModel):
    scheme: ParkingCertificationScheme
    level: ParkingCertificationLevel


class ParkingItem(BaseModel):
    id: UUID
    name: str
    postal_code: str | None
    city: str | None
    country: str
    timezone: str
    latitude: Decimal | None
    longitude: Decimal | None
    # D101: a place without coordinates is listed with "location missing", never guessed.
    has_coordinates: bool
    # As the crow flies from the search point; None without a point or coordinates.
    distance_km: Decimal | None
    spaces: int | None
    reefer_plug_count: int | None
    trailer_drop_allowed: bool | None
    adr_vehicles_allowed: bool | None
    booking_possible: bool
    booking_required: bool
    services: list[ParkingService]
    # In its own currency (D28); conversion comes with the currency tables (2B-3d).
    night_price: Decimal | None
    price_currency: str | None
    # The days the certificates were checked for (D114: every day of the stop).
    checked_from: date
    checked_until: date
    # Weakest level per scheme held on every day of the stop.
    certificates: list[CertificateLevel]
    # Schemes that met the asked minimum (D114: either one is enough).
    matched_schemes: list[ParkingCertificationScheme]
    # D95: the country's level, country-wide risk areas included; None = unknown, not low.
    # Region and road levels need the area's ISO 3166-2 region (later).
    country_risk_level: int | None


class ParkingSearchResult(BaseModel):
    total: int
    limit: int
    offset: int
    # Areas left out only because a filtered value (or, in a distance search, the location)
    # is not recorded.
    unknown_count: int
    items: list[ParkingItem]


class CertificatePeriodItem(BaseModel):
    scheme: ParkingCertificationScheme
    level: ParkingCertificationLevel
    valid_from: date
    valid_until: date | None
    document_ref: str | None


class ParkingDetail(ParkingItem):
    address: str | None
    opening_hours: dict[str, Any] | None
    archived_at: datetime | None
    # Every period, past and future, newest first (D67: history stays).
    certificate_periods: list[CertificatePeriodItem]


def _today_in(timezone: str) -> date:
    return datetime.now(ZoneInfo(timezone)).date()


def _country_levels(session: Session, countries: set[str], day: date) -> dict[str, int | None]:
    """Country level per country on `day` (D95: the higher of the reports and any country-wide
    risk area wins; region and road rows do not apply to a whole country)."""
    if not countries:
        return {}
    reports: dict[date, dict[str, int]] = defaultdict(dict)
    rows = session.execute(
        select(
            CargoCrimeReport.report_month, CargoCrimeCount.country, CargoCrimeCount.incident_count
        )
        .join(CargoCrimeCount, CargoCrimeCount.report_id == CargoCrimeReport.id)
        .where(CargoCrimeCount.country.in_(countries))
    )
    for month, country, count in rows:
        # Two sources for one month: keep the higher count (the conservative reading).
        reports[month][country] = max(count, reports[month].get(country, 0))
    areas = [
        RiskAreaRule(a.country, a.region, a.road_ref, a.level, a.valid_from, a.valid_until)
        for a in session.scalars(select(RiskArea).where(RiskArea.country.in_(countries)))
    ]
    return {
        c: effective_risk_level(
            country_risk(c, reports, day).level,
            areas,
            country=c,
            region=None,
            road_ref=None,
            day=day,
        )
        for c in countries
    }


def _certificates(
    session: Session, location_ids: Sequence[UUID]
) -> dict[UUID, list[ParkingCertification]]:
    out: dict[UUID, list[ParkingCertification]] = defaultdict(list)
    if location_ids:
        for cert in session.scalars(
            select(ParkingCertification)
            .where(ParkingCertification.location_id.in_(location_ids))
            .order_by(ParkingCertification.valid_from.desc())
        ):
            out[cert.location_id].append(cert)
    return out


def _facts(details: ParkingDetails, certs: list[ParkingCertification]) -> ParkingFacts:
    return ParkingFacts(
        spaces=details.spaces,
        reefer_plug_count=details.reefer_plug_count,
        trailer_drop_allowed=details.trailer_drop_allowed,
        adr_vehicles_allowed=details.adr_vehicles_allowed,
        booking_possible=details.booking_possible,
        services=frozenset(ParkingService(s) for s in details.services),
        certificates=[
            CertificatePeriod(
                ParkingCertificationScheme(c.scheme),
                ParkingCertificationLevel(c.level),
                c.valid_from,
                c.valid_until,
            )
            for c in certs
        ],
    )


def _night_price(details: ParkingDetails) -> Decimal | None:
    cents = details.night_price_cents
    return None if cents is None else cents_to_decimal(cents)


_Hit = tuple[Location, ParkingDetails, Evaluation, tuple[date, date], Decimal | None]


def _item_fields(
    place: Location,
    details: ParkingDetails,
    evaluation: Evaluation,
    stop: tuple[date, date],
    distance: Decimal | None,
    risk: int | None,
) -> dict[str, Any]:
    return {
        "id": place.id,
        "name": place.name,
        "postal_code": place.postal_code,
        "city": place.city,
        "country": place.country,
        "timezone": place.timezone,
        "latitude": place.latitude,
        "longitude": place.longitude,
        "has_coordinates": place.latitude is not None,
        "distance_km": distance,
        "spaces": details.spaces,
        "reefer_plug_count": details.reefer_plug_count,
        "trailer_drop_allowed": details.trailer_drop_allowed,
        "adr_vehicles_allowed": details.adr_vehicles_allowed,
        "booking_possible": details.booking_possible,
        "booking_required": place.booking_required,
        "services": sorted(ParkingService(s) for s in details.services),
        "night_price": _night_price(details),
        "price_currency": details.price_currency,
        "checked_from": stop[0],
        "checked_until": stop[1],
        "certificates": [
            CertificateLevel(scheme=s, level=lv) for s, lv in sorted(evaluation.levels.items())
        ],
        "matched_schemes": list(evaluation.matched_schemes),
        "country_risk_level": risk,
    }


def _stop(on: date | None, on_until: date | None, timezone: str) -> tuple[date, date]:
    try:
        return stop_days(on or _today_in(timezone), on_until)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("/parkings", response_model=ParkingSearchResult)
def search_parkings(
    _: ReaderDep,
    session: SessionDep,
    lat: Annotated[Decimal | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[Decimal | None, Query(ge=-180, le=180)] = None,
    radius_km: Annotated[Decimal | None, Query(gt=0, le=MAX_RADIUS_KM)] = None,
    on: Annotated[date | None, Query(description="First day of the stop; default today")] = None,
    on_until: Annotated[date | None, Query(description="Last day of the stop")] = None,
    eu_sspa_min: Annotated[ParkingCertificationLevel | None, Query()] = None,
    tapa_psr_min: Annotated[ParkingCertificationLevel | None, Query()] = None,
    services: Annotated[list[ParkingService] | None, Query()] = None,
    min_reefer_plugs: Annotated[int | None, Query(ge=1, le=10_000)] = None,
    min_spaces: Annotated[int | None, Query(ge=1, le=10_000)] = None,
    trailer_drop: bool = False,
    adr: bool = False,
    bookable: bool = False,
    country: Annotated[str | None, Query(pattern=r"^[A-Z]{2}$")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ParkingSearchResult:
    point_given = [v is not None for v in (lat, lon)]
    if any(point_given) and not all(point_given):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give both lat and lon")
    if radius_km is not None and lat is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "radius_km needs lat and lon")
    if on_until is not None and on is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "on_until needs on")
    try:
        criteria = ParkingCriteria(
            eu_sspa_min=eu_sspa_min,
            tapa_psr_min=tapa_psr_min,
            services=frozenset(services or ()),
            min_reefer_plugs=min_reefer_plugs,
            min_spaces=min_spaces,
            trailer_drop=trailer_drop,
            adr=adr,
            bookable=bookable,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if on is not None:
        _stop(on, on_until, "UTC")  # validate once before touching the database

    query = (
        select(Location, ParkingDetails)
        .join(ParkingDetails, ParkingDetails.location_id == Location.id)
        .where(Location.type == LocationType.PARKING.value, Location.archived_at.is_(None))
    )
    if country is not None:
        query = query.where(Location.country == country)
    box = (
        bounding_box(lat, lon, radius_km)
        if lat is not None and lon is not None and radius_km is not None
        else None
    )
    if box is not None:
        # Prefilter in the database: rows surely outside the circle are not loaded. Rows without
        # coordinates stay, because they are counted as unknown.
        query = query.where(
            or_(
                Location.latitude.is_(None),
                Location.latitude.between(box[0], box[1])
                & Location.longitude.between(box[2], box[3]),
            )
        )
    rows = [(p, d) for p, d in session.execute(query.order_by(Location.name))]

    certs = _certificates(session, [place.id for place, _d in rows])
    matched: list[_Hit] = []
    unknown = 0
    for place, details in rows:
        stop = _stop(on, on_until, place.timezone)
        evaluation = evaluate(_facts(details, certs[place.id]), criteria, stop[0], stop[1])
        distance = None
        if lat is not None and lon is not None and place.latitude is not None:
            assert place.longitude is not None  # ck_locations_coordinates_pair
            distance = haversine_km(lat, lon, place.latitude, place.longitude)
        if radius_km is not None:
            if place.latitude is None:
                # The location is unknown, so whether it lies inside the circle is unknown too.
                if evaluation.match is not Match.NO:
                    unknown += 1
                continue
            assert box is not None and place.longitude is not None and distance is not None
            if not (box[0] <= place.latitude <= box[1] and box[2] <= place.longitude <= box[3]):
                continue
            if distance > radius_km:
                continue
        if evaluation.match is Match.UNKNOWN:
            unknown += 1
        elif evaluation.match is Match.YES:
            matched.append((place, details, evaluation, stop, distance))

    if lat is not None:
        # Nearest first; areas without coordinates last, by name.
        matched.sort(key=lambda m: (m[4] is None, m[4] or Decimal(0), m[0].name))
    page = matched[offset : offset + limit]
    # The risk level is for the first day of the stop, the same day the card shows; without `on`
    # that is today in each area's own time zone, so it can differ across the date line.
    by_day: dict[date, set[str]] = defaultdict(set)
    for p, _d, _e, stop, _dist in page:
        by_day[stop[0]].add(p.country)
    risks = {
        (country, day): level
        for day, countries in by_day.items()
        for country, level in _country_levels(session, countries, day).items()
    }
    return ParkingSearchResult(
        total=len(matched),
        limit=limit,
        offset=offset,
        unknown_count=unknown,
        items=[
            ParkingItem(**_item_fields(p, d, e, s, dist, risks[(p.country, s[0])]))
            for p, d, e, s, dist in page
        ],
    )


@router.get("/parkings/{parking_id}", response_model=ParkingDetail)
def get_parking(
    parking_id: UUID,
    _: ReaderDep,
    session: SessionDep,
    on: Annotated[date | None, Query()] = None,
    on_until: Annotated[date | None, Query()] = None,
) -> ParkingDetail:
    row = session.execute(
        select(Location, ParkingDetails)
        .join(ParkingDetails, ParkingDetails.location_id == Location.id)
        .where(Location.id == parking_id, Location.type == LocationType.PARKING.value)
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "parking not found")
    if on_until is not None and on is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "on_until needs on")
    place, details = row
    certs = _certificates(session, [place.id])[place.id]
    stop = _stop(on, on_until, place.timezone)
    evaluation = evaluate(_facts(details, certs), ParkingCriteria(), stop[0], stop[1])
    risk = _country_levels(session, {place.country}, stop[0])[place.country]
    return ParkingDetail(
        **_item_fields(place, details, evaluation, stop, None, risk),
        address=place.address,
        opening_hours=place.opening_hours,
        archived_at=place.archived_at,
        certificate_periods=[
            CertificatePeriodItem(
                scheme=ParkingCertificationScheme(c.scheme),
                level=ParkingCertificationLevel(c.level),
                valid_from=c.valid_from,
                valid_until=c.valid_until,
                document_ref=c.document_ref,
            )
            for c in certs
        ],
    )
