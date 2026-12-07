"""Carrier insurances and their Plan Check rules (D125). Pure domain module.

`carrier_insurances` holds validity periods (D67): one row per period, both ends inclusive, and
periods of one carrier and type never overlap (database exclusion constraint).

Plan Check (D77) for the days a carrier drives (a Job or a trip, first to last day):

| Type      | Not covered on a driving day | No row at all  | Expires within 30 days |
|-----------|------------------------------|----------------|------------------------|
| cargo     | BLOCKED                      | OPEN           | notice (OK + reason)   |
| liability | RISK                         | no check       | no check               |

"Not covered" means some driving day falls outside every period of that type: the insurance has
expired, or a gap or a later start leaves the day uncovered. The own carrier (D73) follows the same
rules. The 30 days are counted from today, like the other expiry notices.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from domain.time_types import CheckLevel

EXPIRY_NOTICE_DAYS = 30


class InsuranceType(StrEnum):
    # Cargo liability insurance, e.g. for CMR liability.
    CARGO = "cargo"
    # General liability insurance.
    LIABILITY = "liability"


class InsuranceCheckReason(StrEnum):
    COVERED = "covered"
    EXPIRES_SOON = "expires_soon"
    NOT_COVERED = "not_covered"
    MISSING = "missing"


@dataclass(frozen=True)
class InsurancePeriod:
    type: InsuranceType
    valid_from: date
    valid_until: date

    def __post_init__(self) -> None:
        if self.valid_from > self.valid_until:
            raise ValueError("valid_from must not be after valid_until")


@dataclass(frozen=True)
class InsuranceCheck:
    type: InsuranceType
    level: CheckLevel
    reason: InsuranceCheckReason


def _covers(periods: Sequence[InsurancePeriod], day: date) -> bool:
    return any(p.valid_from <= day <= p.valid_until for p in periods)


def check_insurance(
    insurance_type: InsuranceType,
    periods: Sequence[InsurancePeriod],
    first_day: date,
    last_day: date,
    today: date,
) -> InsuranceCheck | None:
    """Check one insurance type for the driving days `first_day`..`last_day`.

    Returns None when the rule gives no result (liability insurance missing).
    """
    if first_day > last_day:
        raise ValueError("first_day must not be after last_day")
    own = [p for p in periods if p.type is insurance_type]
    cargo = insurance_type is InsuranceType.CARGO

    if not own:
        if cargo:
            return InsuranceCheck(insurance_type, CheckLevel.OPEN, InsuranceCheckReason.MISSING)
        return None

    day = first_day
    while day <= last_day:
        if not _covers(own, day):
            level = CheckLevel.BLOCKED if cargo else CheckLevel.RISK
            return InsuranceCheck(insurance_type, level, InsuranceCheckReason.NOT_COVERED)
        day += timedelta(days=1)

    if cargo and _covers(own, today):
        # End of the unbroken cover from today on: follow periods that continue it.
        end = today
        while _covers(own, end + timedelta(days=1)):
            end = max(
                p.valid_until
                for p in own
                if p.valid_from <= end + timedelta(days=1) <= p.valid_until
            )
        if end <= today + timedelta(days=EXPIRY_NOTICE_DAYS):
            return InsuranceCheck(insurance_type, CheckLevel.OK, InsuranceCheckReason.EXPIRES_SOON)
    return InsuranceCheck(insurance_type, CheckLevel.OK, InsuranceCheckReason.COVERED)
