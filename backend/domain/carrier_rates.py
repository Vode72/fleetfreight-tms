"""Carrier marker, rate periods and domestic price per Job (D98, Ehdotus). Pure domain module.

- The tractor is chosen by its registration; its carrier comes from `trucks.carrier_id`, and the
  carrier's marker is own, contract or spot (`carriers.agreement`, NULL for the own carrier).
- The marker decides how a Job's domestic charge is priced:
  - own: no charge and no warning (our own tractor is not bought);
  - contract: from the carrier's rate periods (`carrier_rates`, D67): max(km x km price, minimum)
    for ONE Job. The rate is the one valid on the day the Job is OPENED and it is locked then:
    a later change of the rate does not change an opened Job (the km may still change);
  - spot: the price agreed for the Job. It is agreed before the Job is opened: opening a spot Job
    without an agreed price is blocked (`opening_blockers`); a spot carrier has no rate periods.
- Domestic km = loaded + empty km of ONE Job. The minimum applies per Job, not per trip: two Jobs
  of the same trip both get their own. When km x km price equals the minimum, "km" decides.
- A missing price (contract without a rate on the opening day, spot not yet agreed on a draft Job)
  is a warning, never a block in pricing (rule 8): no amount, and the warning says which.
- Subcontractor prices are always in euros (the database accepts only EUR).

Money is stored as `*_e4` (km price) and `*_cents` (minimum, agreed price) and calculated as
Decimal, ROUND_HALF_UP (rule 3, D28; conversions in domain.money).

The allowed values are stored in the database as CHECK constraints (db/models.py and the
migrations); tests/test_domain_carrier_rates.py keeps both in step.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from domain.money import cents_to_decimal, e4_to_decimal, quantize_cents
from domain.parties import CarrierType

CURRENCY = "EUR"  # D98: subcontractor prices are always in euros


class CarrierAgreement(StrEnum):
    """How a subcontractor works for us. The own carrier has none (NULL)."""

    CONTRACT = "contract"  # framework agreement, agreed rates
    SPOT = "spot"  # one-off purchase


class CarrierMarker(StrEnum):
    """The marker shown next to a tractor's registration: own / contract / spot."""

    OWN = "own"
    CONTRACT = "contract"
    SPOT = "spot"


class PriceRule(StrEnum):
    """Which rule decided a Job's domestic charge."""

    KM = "km"  # domestic km x km price (contract)
    MINIMUM = "minimum"  # the carrier's minimum charge per Job (contract)
    AGREED = "agreed"  # the price agreed for the Job (spot)


class PriceWarning(StrEnum):
    """A missing price: shown as a warning, never a block in pricing (rule 8)."""

    RATE_MISSING = "rate_missing"  # contract: no rate period covers the Job's opening day
    AGREED_PRICE_MISSING = "agreed_price_missing"  # spot: no price agreed yet (draft Job)


class OpeningBlock(StrEnum):
    """Why a Job cannot be opened (D98)."""

    AGREED_PRICE_MISSING = "agreed_price_missing"  # spot: the price is agreed before opening
    EXECUTION_HOLD = "execution_hold"  # someone has stopped the execution (D117)


def validate_agreement(
    carrier_type: CarrierType, agreement: CarrierAgreement | None
) -> CarrierAgreement | None:
    """The own carrier has no agreement; every subcontractor has one."""
    if carrier_type is CarrierType.OWN and agreement is not None:
        raise ValueError("the own carrier has no agreement")
    if carrier_type is CarrierType.SUBCONTRACTOR and agreement is None:
        raise ValueError("a subcontractor needs an agreement (contract or spot)")
    return agreement


def carrier_marker(carrier_type: CarrierType, agreement: CarrierAgreement | None) -> CarrierMarker:
    validate_agreement(carrier_type, agreement)
    if agreement is None:
        return CarrierMarker.OWN
    return CarrierMarker(agreement.value)


@dataclass(frozen=True)
class CarrierRate:
    """One rate period of a carrier, both ends inclusive (valid_until None = open-ended)."""

    valid_from: date
    valid_until: date | None
    km_price_e4: int
    minimum_charge_cents: int
    currency: str = CURRENCY

    def __post_init__(self) -> None:
        if self.valid_until is not None and self.valid_until < self.valid_from:
            raise ValueError("valid_until must not be before valid_from")
        for name in ("km_price_e4", "minimum_charge_cents"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative int")
        if self.currency != CURRENCY:
            raise ValueError("a carrier rate is always in euros (EUR)")

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_until is None or day <= self.valid_until)

    @property
    def km_price(self) -> Decimal:
        return e4_to_decimal(self.km_price_e4)

    @property
    def minimum_charge(self) -> Decimal:
        return cents_to_decimal(self.minimum_charge_cents)


def rate_on(rates: Iterable[CarrierRate], day: date) -> CarrierRate | None:
    """The carrier's rate on `day`, or None when no period covers it (a warning, not an error).

    For a contract Job, `day` is the day the Job is opened; the rate found is locked to the Job.

    Periods of one carrier never overlap (D67; the database refuses overlaps), so at most one
    matches; two matches mean broken input and raise.
    """
    matching = [r for r in rates if r.covers(day)]
    if len(matching) > 1:
        raise ValueError(f"overlapping rate periods on {day.isoformat()}")
    return matching[0] if matching else None


def _km(value: Decimal | int, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or an int, never a float")
    km = Decimal(value)
    if not km.is_finite() or km < 0:
        raise ValueError(f"{name} must be zero or more")
    return km


def domestic_km(loaded_km: Decimal | int, empty_km: Decimal | int) -> Decimal:
    """A Job's domestic km: loaded driving plus driving empty (both the Job's own legs)."""
    return _km(loaded_km, "loaded_km") + _km(empty_km, "empty_km")


def agreed_price(value: Decimal) -> Decimal:
    """A spot Job's agreed price: euros, whole cents, zero or more."""
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise TypeError("agreed price must be a Decimal, never a float")
    if not value.is_finite() or value < 0:
        raise ValueError("agreed price must be zero or more")
    if quantize_cents(value) != value:
        raise ValueError("agreed price must be in whole cents")
    return quantize_cents(value)


def opening_blockers(
    marker: CarrierMarker, agreed: Decimal | None, *, execution_held: bool = False
) -> tuple[OpeningBlock, ...]:
    """What blocks opening a Job: a spot Job needs its agreed price first (D98), and an execution
    hold on the Job, its carrier or its trips is released first (`domain.holds.holds_on_job`)."""
    blocks = []
    if marker is CarrierMarker.SPOT and agreed is None:
        blocks.append(OpeningBlock.AGREED_PRICE_MISSING)
    if execution_held:
        blocks.append(OpeningBlock.EXECUTION_HOLD)
    return tuple(blocks)


@dataclass(frozen=True)
class DomesticPrice:
    """The domestic charge of one Job, in euros.

    Own carrier: no amount and no warning. Missing price: no amount and one warning.
    `km_amount`, `km_price` and `minimum_charge` are set for a priced contract Job only.
    """

    marker: CarrierMarker
    domestic_km: Decimal
    rule: PriceRule | None
    amount: Decimal | None  # whole cents
    km_amount: Decimal | None = None  # domestic km x km price, whole cents
    km_price: Decimal | None = None
    minimum_charge: Decimal | None = None
    warnings: tuple[PriceWarning, ...] = ()

    @property
    def missing(self) -> bool:
        """A subcontractor Job whose price is not known yet."""
        return self.marker is not CarrierMarker.OWN and self.amount is None


def domestic_price(
    marker: CarrierMarker,
    loaded_km: Decimal | int,
    empty_km: Decimal | int,
    rate: CarrierRate | None = None,
    agreed: Decimal | None = None,
) -> DomesticPrice:
    """One Job's domestic charge by the carrier's marker (D98).

    contract: max(domestic km x km price, minimum) with the rate locked at opening; a tie is "km".
    spot: the agreed price. own: nothing to charge. A rate is given for contract only and an
    agreed price for spot only; anything else is broken input and raises.
    """
    km = domestic_km(loaded_km, empty_km)
    if marker is not CarrierMarker.CONTRACT and rate is not None:
        raise ValueError(f"a {marker.value} Job is not priced from a rate")
    if marker is not CarrierMarker.SPOT and agreed is not None:
        raise ValueError(f"a {marker.value} Job has no agreed price")
    if marker is CarrierMarker.OWN:
        return DomesticPrice(marker, km, rule=None, amount=None)
    if marker is CarrierMarker.SPOT:
        if agreed is None:
            return DomesticPrice(
                marker, km, None, None, warnings=(PriceWarning.AGREED_PRICE_MISSING,)
            )
        return DomesticPrice(marker, km, PriceRule.AGREED, agreed_price(agreed))
    if rate is None:
        return DomesticPrice(marker, km, None, None, warnings=(PriceWarning.RATE_MISSING,))
    km_amount = quantize_cents(km * rate.km_price)
    minimum = rate.minimum_charge
    rule = PriceRule.KM if km_amount >= minimum else PriceRule.MINIMUM
    return DomesticPrice(
        marker,
        km,
        rule,
        amount=km_amount if rule is PriceRule.KM else minimum,
        km_amount=km_amount,
        km_price=rate.km_price,
        minimum_charge=minimum,
    )


@dataclass(frozen=True)
class JobKm:
    """A Job's own domestic km, its carrier's marker and its price input.

    `rate`: a contract Job's rate locked at opening (None = missing). `agreed`: a spot Job's price.
    """

    job_ref: str
    marker: CarrierMarker
    loaded_km: Decimal | int
    empty_km: Decimal | int
    rate: CarrierRate | None = None
    agreed: Decimal | None = None


@dataclass(frozen=True)
class JobsPrice:
    """Domestic charges of several Jobs (e.g. one trip's), in euros.

    The total covers priced subcontractor Jobs; own Jobs add nothing and are never "missing".
    """

    per_job: dict[str, DomesticPrice]
    total: Decimal
    missing_price_jobs: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.missing_price_jobs


def price_jobs(jobs: Sequence[JobKm]) -> JobsPrice:
    """Price every Job on its own: each Job has its own km and its own minimum (never pooled)."""
    refs = [j.job_ref for j in jobs]
    if len(set(refs)) != len(refs):
        raise ValueError("job_ref must be unique")
    per_job = {
        j.job_ref: domestic_price(j.marker, j.loaded_km, j.empty_km, j.rate, j.agreed) for j in jobs
    }
    total = sum((p.amount for p in per_job.values() if p.amount is not None), start=Decimal("0.00"))
    return JobsPrice(
        per_job=per_job,
        total=quantize_cents(total),
        missing_price_jobs=tuple(ref for ref, p in per_job.items() if p.missing),
    )
