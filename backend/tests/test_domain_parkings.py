"""Parking search rules (D114): certificates over the stop, unknown values, distance."""

from datetime import date
from decimal import Decimal

import pytest

from domain.locations import (
    ParkingCertificationLevel as L,
)
from domain.locations import (
    ParkingCertificationScheme as S,
)
from domain.locations import (
    ParkingService,
)
from domain.parkings import (
    MAX_STOP_DAYS,
    CertificatePeriod,
    Match,
    ParkingCriteria,
    ParkingFacts,
    bounding_box,
    evaluate,
    haversine_km,
    level_rank,
    scheme_level_through,
    stop_days,
)

D = date(2026, 12, 3)


def _facts(**kw: object) -> ParkingFacts:
    values: dict[str, object] = {
        "spaces": 50,
        "reefer_plug_count": 10,
        "trailer_drop_allowed": True,
        "adr_vehicles_allowed": True,
        "booking_possible": True,
        "services": frozenset({ParkingService.SHOWER, ParkingService.TOILET}),
        "certificates": (),
        **kw,
    }
    return ParkingFacts(**values)  # type: ignore[arg-type]


# --- levels


def test_level_order_within_each_scheme() -> None:
    eu = [L.BRONZE, L.SILVER, L.GOLD, L.PLATINUM]
    assert [level_rank(S.EU_SSPA, lv) for lv in eu] == [1, 2, 3, 4]
    # TAPA PSR: level 1 is the highest
    tapa = [L.LEVEL_3, L.LEVEL_2, L.LEVEL_1]
    assert [level_rank(S.TAPA_PSR, lv) for lv in tapa] == [1, 2, 3]


def test_level_of_another_scheme_is_rejected() -> None:
    with pytest.raises(ValueError):
        level_rank(S.EU_SSPA, L.LEVEL_1)
    with pytest.raises(ValueError):
        ParkingCriteria(tapa_psr_min=L.GOLD)


# --- certificates over the stop


def test_period_ends_are_inclusive_and_open_end_holds() -> None:
    p = CertificatePeriod(S.EU_SSPA, L.GOLD, date(2026, 1, 1), date(2026, 12, 3))
    assert scheme_level_through([p], S.EU_SSPA, D, D) is L.GOLD
    assert scheme_level_through([p], S.EU_SSPA, D, date(2026, 12, 4)) is None
    open_end = CertificatePeriod(S.EU_SSPA, L.GOLD, date(2026, 1, 1), None)
    assert scheme_level_through([open_end], S.EU_SSPA, D, date(2026, 12, 16)) is L.GOLD


def test_gap_between_expired_period_and_renewal_is_not_certified() -> None:
    periods = [
        CertificatePeriod(S.TAPA_PSR, L.LEVEL_3, date(2025, 1, 1), date(2026, 11, 28)),
        CertificatePeriod(S.TAPA_PSR, L.LEVEL_3, date(2026, 12, 3), None),
    ]
    assert scheme_level_through(periods, S.TAPA_PSR, date(2026, 11, 30), date(2026, 11, 30)) is None
    # a stop that spans the gap is not covered either
    assert scheme_level_through(periods, S.TAPA_PSR, date(2026, 11, 27), D) is None
    assert scheme_level_through(periods, S.TAPA_PSR, D, D) is L.LEVEL_3


def test_back_to_back_renewal_covers_the_stop_at_the_weaker_level() -> None:
    periods = [
        CertificatePeriod(S.EU_SSPA, L.GOLD, date(2025, 1, 1), date(2026, 12, 3)),
        CertificatePeriod(S.EU_SSPA, L.SILVER, date(2026, 12, 4), None),
    ]
    assert scheme_level_through(periods, S.EU_SSPA, D, date(2026, 12, 5)) is L.SILVER
    facts = _facts(certificates=periods)
    gold = ParkingCriteria(eu_sspa_min=L.GOLD)
    assert evaluate(facts, gold, D, D).match is Match.YES
    assert evaluate(facts, gold, D, date(2026, 12, 5)).match is Match.NO


def test_either_scheme_is_enough_and_result_says_which() -> None:
    facts = _facts(certificates=[CertificatePeriod(S.TAPA_PSR, L.LEVEL_1, date(2026, 1, 1), None)])
    both = ParkingCriteria(eu_sspa_min=L.SILVER, tapa_psr_min=L.LEVEL_2)
    result = evaluate(facts, both, D, D)
    assert result.match is Match.YES
    assert result.matched_schemes == (S.TAPA_PSR,)
    assert result.levels == {S.TAPA_PSR: L.LEVEL_1}
    # TAPA level 3 is below "at least level 2"
    weak = _facts(certificates=[CertificatePeriod(S.TAPA_PSR, L.LEVEL_3, date(2026, 1, 1), None)])
    assert evaluate(weak, both, D, D).match is Match.NO


def test_no_certificate_filter_matches_uncertified_area() -> None:
    assert evaluate(_facts(), ParkingCriteria(), D, D).match is Match.YES


# --- other filters and unknown values


def test_services_must_all_be_present() -> None:
    asked = ParkingCriteria(services=frozenset({ParkingService.SHOWER, ParkingService.FUEL}))
    assert evaluate(_facts(), asked, D, D).match is Match.NO
    ok = ParkingCriteria(services=frozenset({ParkingService.SHOWER}))
    assert evaluate(_facts(), ok, D, D).match is Match.YES


@pytest.mark.parametrize(
    ("field", "criteria"),
    [
        ("reefer_plug_count", ParkingCriteria(min_reefer_plugs=5)),
        ("spaces", ParkingCriteria(min_spaces=20)),
        ("trailer_drop_allowed", ParkingCriteria(trailer_drop=True)),
        ("adr_vehicles_allowed", ParkingCriteria(adr=True)),
    ],
)
def test_unrecorded_value_is_unknown_not_no(field: str, criteria: ParkingCriteria) -> None:
    assert evaluate(_facts(**{field: None}), criteria, D, D).match is Match.UNKNOWN
    # without the filter the unknown value does not matter
    assert evaluate(_facts(**{field: None}), ParkingCriteria(), D, D).match is Match.YES


def test_minimums_and_flags() -> None:
    assert evaluate(_facts(), ParkingCriteria(min_reefer_plugs=11), D, D).match is Match.NO
    assert evaluate(_facts(), ParkingCriteria(min_reefer_plugs=10), D, D).match is Match.YES
    no_drop = _facts(trailer_drop_allowed=False)
    assert evaluate(no_drop, ParkingCriteria(trailer_drop=True), D, D).match is Match.NO
    not_bookable = _facts(booking_possible=False)
    assert evaluate(not_bookable, ParkingCriteria(bookable=True), D, D).match is Match.NO
    with pytest.raises(ValueError):
        ParkingCriteria(min_spaces=0)


def test_a_sure_no_wins_over_unknown() -> None:
    facts = _facts(adr_vehicles_allowed=None, reefer_plug_count=2)
    criteria = ParkingCriteria(adr=True, min_reefer_plugs=5)
    assert evaluate(facts, criteria, D, D).match is Match.NO


# --- stop period


def test_stop_days() -> None:
    assert stop_days(D, None) == (D, D)
    assert stop_days(D, date(2026, 12, 5)) == (D, date(2026, 12, 5))
    with pytest.raises(ValueError):
        stop_days(D, date(2026, 12, 2))
    with pytest.raises(ValueError):
        stop_days(D, date(2026, 12, 3 + MAX_STOP_DAYS))


# --- distance


def test_haversine_known_distances() -> None:
    # Helsinki - Tallinn about 80 km; the same point is 0
    hel = (Decimal("60.1699"), Decimal("24.9384"))
    tll = (Decimal("59.4370"), Decimal("24.7536"))
    km = haversine_km(*hel, *tll)
    assert Decimal(80) < km < Decimal(84)
    assert haversine_km(*hel, *hel) == Decimal("0.0")
    assert km.as_tuple().exponent == -1


def test_bounding_box_contains_the_circle() -> None:
    lat, lon, r = Decimal("54.0"), Decimal("10.0"), Decimal(100)
    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, r)
    for dlat, dlon in ((Decimal("0.89"), 0), (Decimal("-0.89"), 0), (0, Decimal("1.5"))):
        p = (lat + dlat, lon + dlon)
        if haversine_km(lat, lon, *p) <= r:
            assert min_lat <= p[0] <= max_lat and min_lon <= p[1] <= max_lon
    # near the antimeridian the longitude opens to the whole globe
    assert bounding_box(Decimal(0), Decimal("179.9"), r)[2:] == (Decimal(-180), Decimal(180))
