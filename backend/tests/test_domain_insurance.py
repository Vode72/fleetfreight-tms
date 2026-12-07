from datetime import date, timedelta

import pytest

from domain.insurance import (
    InsuranceCheck,
    InsuranceCheckReason,
    InsurancePeriod,
    InsuranceType,
    check_insurance,
)
from domain.time_types import CheckLevel

CARGO = InsuranceType.CARGO
LIABILITY = InsuranceType.LIABILITY
TODAY = date(2026, 12, 7)


def _period(kind: InsuranceType, start: date, end: date) -> InsurancePeriod:
    return InsurancePeriod(kind, start, end)


def _check(
    kind: InsuranceType, periods: list[InsurancePeriod], first: date, last: date
) -> InsuranceCheck | None:
    return check_insurance(kind, periods, first, last, TODAY)


def test_cargo_covered() -> None:
    periods = [_period(CARGO, date(2026, 1, 1), date(2027, 6, 30))]
    result = _check(CARGO, periods, date(2026, 12, 10), date(2026, 12, 12))
    assert result == InsuranceCheck(CARGO, CheckLevel.OK, InsuranceCheckReason.COVERED)


def test_cargo_expired_during_the_trip_is_blocked() -> None:
    periods = [_period(CARGO, date(2026, 1, 1), date(2026, 12, 11))]
    result = _check(CARGO, periods, date(2026, 12, 10), date(2026, 12, 12))
    assert result is not None
    assert (result.level, result.reason) == (CheckLevel.BLOCKED, InsuranceCheckReason.NOT_COVERED)


def test_cargo_missing_is_open() -> None:
    liability_only = [_period(LIABILITY, date(2026, 1, 1), date(2027, 1, 1))]
    result = _check(CARGO, liability_only, date(2026, 12, 10), date(2026, 12, 10))
    assert result is not None
    assert (result.level, result.reason) == (CheckLevel.OPEN, InsuranceCheckReason.MISSING)


def test_cargo_expiring_within_30_days_is_a_notice() -> None:
    periods = [_period(CARGO, date(2026, 1, 1), TODAY + timedelta(days=30))]
    result = _check(CARGO, periods, TODAY, TODAY + timedelta(days=1))
    assert result is not None
    assert (result.level, result.reason) == (CheckLevel.OK, InsuranceCheckReason.EXPIRES_SOON)
    later = [_period(CARGO, date(2026, 1, 1), TODAY + timedelta(days=31))]
    result = _check(CARGO, later, TODAY, TODAY)
    assert result is not None and result.reason is InsuranceCheckReason.COVERED


def test_renewal_removes_the_expiry_notice_and_bridges_the_change() -> None:
    old_end = TODAY + timedelta(days=10)
    periods = [
        _period(CARGO, date(2026, 1, 1), old_end),
        _period(CARGO, old_end + timedelta(days=1), old_end + timedelta(days=365)),
    ]
    result = _check(CARGO, periods, old_end, old_end + timedelta(days=1))
    assert result is not None and result.reason is InsuranceCheckReason.COVERED


def test_a_gap_between_periods_is_not_covered() -> None:
    periods = [
        _period(CARGO, date(2026, 1, 1), date(2026, 12, 10)),
        _period(CARGO, date(2026, 12, 12), date(2027, 12, 11)),
    ]
    result = _check(CARGO, periods, date(2026, 12, 10), date(2026, 12, 12))
    assert result is not None and result.level is CheckLevel.BLOCKED


def test_liability_expired_during_the_trip_is_a_risk() -> None:
    periods = [_period(LIABILITY, date(2026, 1, 1), date(2026, 12, 9))]
    result = _check(LIABILITY, periods, date(2026, 12, 9), date(2026, 12, 10))
    assert result is not None
    assert (result.level, result.reason) == (CheckLevel.RISK, InsuranceCheckReason.NOT_COVERED)


def test_liability_missing_gives_no_result() -> None:
    assert _check(LIABILITY, [], TODAY, TODAY) is None
    cargo_only = [_period(CARGO, date(2026, 1, 1), date(2027, 1, 1))]
    assert _check(LIABILITY, cargo_only, TODAY, TODAY) is None


def test_liability_has_no_expiry_notice() -> None:
    periods = [_period(LIABILITY, date(2026, 1, 1), TODAY + timedelta(days=5))]
    result = _check(LIABILITY, periods, TODAY, TODAY)
    assert result is not None and result.reason is InsuranceCheckReason.COVERED


def test_invalid_input_is_rejected() -> None:
    with pytest.raises(ValueError):
        InsurancePeriod(CARGO, date(2026, 2, 1), date(2026, 1, 31))
    with pytest.raises(ValueError):
        check_insurance(CARGO, [], date(2026, 12, 2), date(2026, 12, 1), TODAY)


def test_expiry_notice_follows_a_chain_of_periods() -> None:
    """The cover ends within 30 days even though a second period continues the first."""
    periods = [
        _period(CARGO, date(2026, 1, 1), TODAY + timedelta(days=1)),
        _period(CARGO, TODAY + timedelta(days=2), TODAY + timedelta(days=10)),
    ]
    result = _check(CARGO, periods, TODAY, TODAY)
    assert result is not None and result.reason is InsuranceCheckReason.EXPIRES_SOON
    periods.append(_period(CARGO, TODAY + timedelta(days=11), TODAY + timedelta(days=400)))
    result = _check(CARGO, periods, TODAY, TODAY)
    assert result is not None and result.reason is InsuranceCheckReason.COVERED
