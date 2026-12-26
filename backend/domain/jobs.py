"""Rules of a Job: its truck, the price lock and the drivers' periods. Pure domain module.

Job = truck (D78). Its carrier's marker decides the price (D98), and the price is locked when the
Job is confirmed (D151): a contract Job gets the rate valid that day, a spot Job needs its agreed
price first. Changing the carrier of a confirmed Job locks the price again for the new carrier.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from itertools import pairwise

from domain.carrier_rates import (
    CarrierAgreement,
    CarrierMarker,
    CarrierRate,
    OpeningBlock,
    PriceWarning,
    agreed_price,
    carrier_marker,
    opening_blockers,
    rate_on,
)
from domain.job_states import JobStatus
from domain.parties import CarrierType


class JobOpeningBlocked(ValueError):
    code = "job_opening_blocked"

    def __init__(self, blocks: Sequence[OpeningBlock]) -> None:
        super().__init__(f"the Job cannot be confirmed: {', '.join(b.value for b in blocks)}")
        self.blocks = tuple(blocks)


class CarrierLocked(ValueError):
    """The carrier of a Job under way, done or cancelled does not change."""

    code = "carrier_locked"


def validate_truck(carrier_type: CarrierType, has_truck: bool) -> None:
    """Only a subcontractor's Job may lack the truck (D20); our own truck is always known."""
    if carrier_type is CarrierType.OWN and not has_truck:
        raise ValueError("an own Job needs its truck")


@dataclass(frozen=True)
class LockedPrice:
    """What a confirmed Job keeps: the marker, and the contract rate or the agreed price."""

    marker: CarrierMarker
    rate: CarrierRate | None = None
    agreed: Decimal | None = None
    warnings: tuple[PriceWarning, ...] = ()


def lock_price(
    carrier_type: CarrierType,
    agreement: CarrierAgreement | None,
    rates: Iterable[CarrierRate],
    day: date,
    agreed: Decimal | None,
    *,
    execution_held: bool = False,
) -> LockedPrice:
    """The price of a Job confirmed (or given a new carrier) on `day`.

    A contract carrier without a rate that day is a warning, not a block (D98). An agreed price
    belongs to a spot Job only, so after a carrier change the caller passes the new carrier's.
    """
    marker = carrier_marker(carrier_type, agreement)
    if marker is not CarrierMarker.SPOT and agreed is not None:
        raise ValueError(f"a {marker.value} Job has no agreed price")
    blocks = opening_blockers(marker, agreed, execution_held=execution_held)
    if blocks:
        raise JobOpeningBlocked(blocks)
    if marker is CarrierMarker.CONTRACT:
        rate = rate_on(rates, day)
        return LockedPrice(marker, rate=rate, warnings=() if rate else (PriceWarning.RATE_MISSING,))
    return LockedPrice(marker, agreed=None if agreed is None else agreed_price(agreed))


def carrier_change_relocks(status: JobStatus) -> bool:
    """Whether a new carrier needs a new price lock; CarrierLocked once the Job is under way."""
    if status in (JobStatus.OPEN, JobStatus.ASSIGNED):
        return False
    if status is JobStatus.CONFIRMED:
        return True
    raise CarrierLocked(f"the carrier of a Job in state {status.value} does not change")


@dataclass(frozen=True)
class DriverPeriod:
    """One driver in a Job; None = from the Job's start or to its end."""

    starts_at: datetime | None
    ends_at: datetime | None


def validate_driver_periods(periods: Sequence[DriverPeriod]) -> None:
    """One driver at a time (D21, D78): the periods end after they start and do not overlap."""
    for period in periods:
        if (
            period.starts_at is not None
            and period.ends_at is not None
            and period.ends_at <= period.starts_at
        ):
            raise ValueError("a driver's period must end after it starts")
    # An open start sorts first; two of them always overlap.
    ordered = sorted(
        periods,
        key=lambda p: (p.starts_at is not None, p.starts_at.timestamp() if p.starts_at else 0),
    )
    for first, second in pairwise(ordered):
        if first.ends_at is None or second.starts_at is None or second.starts_at < first.ends_at:
            raise ValueError("the drivers of a Job must not overlap")
