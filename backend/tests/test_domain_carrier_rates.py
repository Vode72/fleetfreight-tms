"""domain.carrier_rates: marker, rate periods and domestic price per Job (D98)."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint

from db.models import Carrier, in_list
from domain.carrier_rates import (
    CarrierAgreement,
    CarrierMarker,
    CarrierRate,
    JobKm,
    OpeningBlock,
    PriceRule,
    PriceWarning,
    carrier_marker,
    domestic_km,
    domestic_price,
    opening_blockers,
    price_jobs,
    rate_on,
    validate_agreement,
)
from domain.parties import CarrierType

MIGRATION = (
    Path(__file__).parents[1]
    / "migrations/versions/fe88a53ffce9_carrier_agreement_and_carrier_rates.py"
)
EUR_MIGRATION = (
    Path(__file__).parents[1] / "migrations/versions/10744b89c6a5_carrier_rates_in_euros_only.py"
)
OWN, CONTRACT, SPOT = CarrierMarker.OWN, CarrierMarker.CONTRACT, CarrierMarker.SPOT

# Demo rate: 1,20 EUR/km, minimum 150 EUR per Job.
DEMO = CarrierRate(date(2026, 1, 1), None, km_price_e4=12000, minimum_charge_cents=15000)


def test_allowed_values() -> None:
    assert [v.value for v in CarrierAgreement] == ["contract", "spot"]
    assert [v.value for v in CarrierMarker] == ["own", "contract", "spot"]
    assert [v.value for v in PriceRule] == ["km", "minimum", "agreed"]
    assert [v.value for v in PriceWarning] == ["rate_missing", "agreed_price_missing"]
    assert [v.value for v in OpeningBlock] == ["agreed_price_missing", "execution_hold"]


def test_model_and_migration_check_lists_match_domain() -> None:
    checks = {
        c.name: str(c.sqltext)
        for c in Carrier.__table__.constraints  # type: ignore[attr-defined]
        if isinstance(c, CheckConstraint) and isinstance(c.name, str)
    }
    expected = in_list("agreement", CarrierAgreement)
    assert checks["ck_carriers_agreement"] == f"agreement IS NULL OR {expected}"
    migration = re.sub(r'"\s*"', "", MIGRATION.read_text(encoding="utf-8"))
    assert f'"agreement IS NULL OR {expected}"' in migration


def test_rates_are_in_euros_only_in_model_and_migration() -> None:
    from db.models import CarrierRate as CarrierRateRow

    checks = {
        c.name: str(c.sqltext)
        for c in CarrierRateRow.__table__.constraints  # type: ignore[attr-defined]
        if isinstance(c, CheckConstraint)
    }
    assert checks["ck_carrier_rates_currency"] == "currency = 'EUR'"
    assert """"currency = 'EUR'""" in EUR_MIGRATION.read_text(encoding="utf-8")


def test_marker() -> None:
    assert carrier_marker(CarrierType.OWN, None) is CarrierMarker.OWN
    assert carrier_marker(CarrierType.SUBCONTRACTOR, CarrierAgreement.CONTRACT) is (
        CarrierMarker.CONTRACT
    )
    assert carrier_marker(CarrierType.SUBCONTRACTOR, CarrierAgreement.SPOT) is CarrierMarker.SPOT
    with pytest.raises(ValueError):
        validate_agreement(CarrierType.OWN, CarrierAgreement.SPOT)
    with pytest.raises(ValueError):
        carrier_marker(CarrierType.SUBCONTRACTOR, None)


def test_rate_validation() -> None:
    with pytest.raises(ValueError):
        CarrierRate(date(2026, 2, 1), date(2026, 1, 31), 12000, 15000)
    with pytest.raises(ValueError):
        CarrierRate(date(2026, 1, 1), None, -1, 15000)
    with pytest.raises(ValueError):
        CarrierRate(date(2026, 1, 1), None, 12000, 15000, currency="eur")
    with pytest.raises(ValueError):  # D98: always euros
        CarrierRate(date(2026, 1, 1), None, 12000, 15000, currency="SEK")
    # A single-day period is allowed (both ends inclusive).
    assert CarrierRate(date(2026, 1, 1), date(2026, 1, 1), 0, 0).covers(date(2026, 1, 1))


def test_rate_on_picks_the_covering_period() -> None:
    old = CarrierRate(date(2025, 1, 1), date(2025, 12, 31), 11000, 14000)
    new = CarrierRate(date(2026, 1, 1), None, 12000, 15000)
    assert rate_on([old, new], date(2025, 12, 31)) is old
    assert rate_on([old, new], date(2026, 1, 1)) is new
    assert rate_on([old, new], date(2030, 6, 1)) is new


def test_rate_on_returns_none_when_no_period_covers_the_day() -> None:
    assert rate_on([], date(2026, 1, 1)) is None
    assert rate_on([DEMO], date(2025, 12, 31)) is None


def test_rate_on_refuses_overlapping_periods() -> None:
    other = CarrierRate(date(2026, 6, 1), date(2026, 6, 30), 13000, 15000)
    with pytest.raises(ValueError):
        rate_on([DEMO, other], date(2026, 6, 15))


def test_domestic_km_is_loaded_plus_empty() -> None:
    assert domestic_km(30, 10) == Decimal(40)
    assert domestic_km(Decimal("12.5"), Decimal("0.4")) == Decimal("12.9")
    with pytest.raises(ValueError):
        domestic_km(-1, 10)
    with pytest.raises(TypeError):
        domestic_km(1.5, 0)  # type: ignore[arg-type]


def test_minimum_decides_on_a_short_job() -> None:
    price = domestic_price(CONTRACT, 30, 10, DEMO)  # 40 km x 1,20 = 48 EUR
    assert price.domestic_km == Decimal(40)
    assert price.km_amount == Decimal("48.00")
    assert price.rule is PriceRule.MINIMUM
    assert price.amount == Decimal("150.00")
    assert price.km_price == Decimal("1.2")
    assert price.minimum_charge == Decimal("150.00")
    assert price.warnings == ()


def test_km_price_decides_on_a_long_job() -> None:
    price = domestic_price(CONTRACT, 100, 30, DEMO)  # 130 km x 1,20 = 156 EUR
    assert price.rule is PriceRule.KM
    assert price.amount == Decimal("156.00")


def test_tie_is_decided_by_km() -> None:
    price = domestic_price(CONTRACT, 125, 0, DEMO)  # 125 km x 1,20 = 150 EUR = minimum
    assert price.km_amount == price.minimum_charge == Decimal("150.00")
    assert price.rule is PriceRule.KM
    assert price.amount == Decimal("150.00")
    assert domestic_price(CONTRACT, Decimal("124.99"), 0, DEMO).rule is PriceRule.MINIMUM


def test_km_amount_rounds_half_up_to_cents() -> None:
    rate = CarrierRate(date(2026, 1, 1), None, km_price_e4=12345, minimum_charge_cents=0)
    # 0.5 km x 1.2345 = 0.61725 -> 0.62
    assert domestic_price(CONTRACT, Decimal("0.5"), 0, rate).amount == Decimal("0.62")


def test_missing_rate_is_a_warning_not_an_error() -> None:
    price = domestic_price(CONTRACT, 30, 10, rate_on([DEMO], date(2025, 6, 1)))
    assert price.warnings == (PriceWarning.RATE_MISSING,)
    assert price.amount is None
    assert price.rule is None
    assert price.km_amount is None
    assert price.missing
    assert price.domestic_km == Decimal(40)  # the km are still known


def test_own_carrier_has_no_charge_and_no_warning() -> None:
    price = domestic_price(OWN, 30, 10)
    assert (price.rule, price.amount, price.warnings) == (None, None, ())
    assert not price.missing
    assert price.domestic_km == Decimal(40)


def test_spot_uses_the_agreed_price() -> None:
    price = domestic_price(SPOT, 300, 20, agreed=Decimal("420.00"))
    assert (price.rule, price.amount, price.warnings) == (PriceRule.AGREED, Decimal("420.00"), ())
    assert price.km_amount is None and price.minimum_charge is None
    draft = domestic_price(SPOT, 300, 20)  # a draft Job: not agreed yet
    assert draft.warnings == (PriceWarning.AGREED_PRICE_MISSING,)
    assert draft.amount is None and draft.missing


def test_agreed_price_is_whole_euro_cents() -> None:
    with pytest.raises(TypeError):
        domestic_price(SPOT, 1, 0, agreed=420.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        domestic_price(SPOT, 1, 0, agreed=Decimal("-1.00"))
    with pytest.raises(ValueError):
        domestic_price(SPOT, 1, 0, agreed=Decimal("420.005"))


def test_price_input_must_match_the_marker() -> None:
    with pytest.raises(ValueError):
        domestic_price(OWN, 1, 0, DEMO)
    with pytest.raises(ValueError):
        domestic_price(SPOT, 1, 0, DEMO)
    with pytest.raises(ValueError):
        domestic_price(CONTRACT, 1, 0, DEMO, agreed=Decimal("100.00"))
    with pytest.raises(ValueError):
        domestic_price(OWN, 1, 0, agreed=Decimal("100.00"))


def test_spot_job_cannot_be_opened_without_an_agreed_price() -> None:
    assert opening_blockers(SPOT, None, execution_held=False) == (
        OpeningBlock.AGREED_PRICE_MISSING,
    )
    assert opening_blockers(SPOT, Decimal("420.00"), execution_held=False) == ()
    # A missing contract rate stays a warning, never blocks opening (rule 8).
    assert opening_blockers(CONTRACT, None, execution_held=False) == ()
    assert opening_blockers(OWN, None, execution_held=False) == ()


def test_an_execution_hold_blocks_opening_any_job() -> None:
    assert opening_blockers(OWN, None, execution_held=True) == (OpeningBlock.EXECUTION_HOLD,)
    assert opening_blockers(SPOT, None, execution_held=True) == (
        OpeningBlock.AGREED_PRICE_MISSING,
        OpeningBlock.EXECUTION_HOLD,
    )


def test_contract_rate_is_the_one_valid_on_the_opening_day() -> None:
    old = CarrierRate(date(2026, 1, 1), date(2026, 6, 30), 12000, 15000)
    new = CarrierRate(date(2026, 7, 1), None, 13000, 16000)
    # Opened 30.6., driven 1.7.: the rate of 30.6. is locked to the Job.
    locked = rate_on([old, new], date(2026, 6, 30))
    assert domestic_price(CONTRACT, 100, 30, locked).amount == Decimal("156.00")


def test_two_jobs_of_one_trip_each_get_their_own_minimum() -> None:
    # One trip, two Jobs (tractor changes at the port, D78): 30 + 10 km and 20 + 5 km.
    result = price_jobs(
        [JobKm("job-1", CONTRACT, 30, 10, DEMO), JobKm("job-2", CONTRACT, 20, 5, DEMO)],
    )
    assert result.per_job["job-1"].rule is PriceRule.MINIMUM
    assert result.per_job["job-2"].rule is PriceRule.MINIMUM
    assert result.per_job["job-1"].amount == result.per_job["job-2"].amount == Decimal("150.00")
    # Not pooled: 65 km for the whole trip would give max(78, 150) = 150, per Job it is 300.
    assert result.total == Decimal("300.00")
    assert result.complete


def test_jobs_mixing_markers_and_missing_prices() -> None:
    result = price_jobs(
        [
            JobKm("job-1", CONTRACT, 100, 30, DEMO),  # km: 156
            JobKm("job-2", CONTRACT, 30, 10, DEMO),  # minimum: 150
            JobKm("job-3", CONTRACT, 50, 0, None),  # contract without a rate on the opening day
            JobKm("job-4", SPOT, 300, 20, agreed=Decimal("420.00")),  # agreed: 420
            JobKm("job-5", SPOT, 80, 0),  # draft spot Job, not agreed yet
            JobKm("job-6", OWN, 200, 40),  # own tractor: nothing to charge, nothing missing
        ]
    )
    assert result.total == Decimal("726.00")
    assert result.missing_price_jobs == ("job-3", "job-5")
    assert not result.complete
    assert result.per_job["job-3"].warnings == (PriceWarning.RATE_MISSING,)
    assert result.per_job["job-5"].warnings == (PriceWarning.AGREED_PRICE_MISSING,)
    assert result.per_job["job-6"].warnings == ()


def test_price_jobs_refuses_duplicate_refs() -> None:
    with pytest.raises(ValueError):
        price_jobs([JobKm("a", CONTRACT, 1, 0, DEMO), JobKm("a", CONTRACT, 1, 0, DEMO)])


def test_own_jobs_only_are_complete() -> None:
    result = price_jobs([JobKm("a", OWN, 10, 0)])
    assert result.total == Decimal("0.00")
    assert result.complete


def test_no_jobs_total_zero() -> None:
    result = price_jobs([])
    assert result.total == Decimal("0.00")
    assert result.complete
