"""Carrier marker, rate periods and domestic price per Job (D98, Ehdotus). Pure domain module.

- The tractor is chosen by its registration; its carrier comes from `trucks.carrier_id`, and the
  carrier's marker is own, contract or spot (`carriers.agreement`, NULL for the own carrier).
- A subcontractor's domestic charge has a km price and a minimum charge, both per carrier and
  in validity periods (D67, `carrier_rates`).
- Domestic km = loaded + empty km of ONE Job; the charge is max(km x km price, minimum) for that
  Job. The minimum applies per Job, not per trip: two Jobs of the same trip both get their own.
- When km x km price equals the minimum, the deciding rule is "km".
- A missing rate is a warning, never a block (rule 8): `rate_on` returns None and
  `domestic_price` returns no amount and the warning `rate_missing`.

Money is stored as `*_e4` (km price) and `*_cents` (minimum) and calculated as Decimal,
ROUND_HALF_UP (rule 3, D28; conversions in domain.money).

The allowed values are stored in the database as CHECK constraints (db/models.py and the
migration); tests/test_domain_carrier_rates.py keeps both in step.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from domain.money import cents_to_decimal, e4_to_decimal, quantize_cents
from domain.parties import CarrierType

_CURRENCY_RE = re.compile(r"[A-Z]{3}")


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

    KM = "km"  # domestic km x km price
    MINIMUM = "minimum"  # the carrier's minimum charge per Job


class PriceWarning(StrEnum):
    # No rate period of the carrier covers the day: shown as a warning, never a block (rule 8).
    RATE_MISSING = "rate_missing"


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
    currency: str = "EUR"

    def __post_init__(self) -> None:
        if self.valid_until is not None and self.valid_until < self.valid_from:
            raise ValueError("valid_until must not be before valid_from")
        for name in ("km_price_e4", "minimum_charge_cents"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative int")
        if not _CURRENCY_RE.fullmatch(self.currency):
            raise ValueError("currency must be an ISO 4217 code")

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


@dataclass(frozen=True)
class DomesticPrice:
    """The domestic charge of one Job. Without a rate: no amount, rule or prices, one warning."""

    domestic_km: Decimal
    rule: PriceRule | None
    amount: Decimal | None  # in `currency`, whole cents
    km_amount: Decimal | None  # domestic km x km price, whole cents
    km_price: Decimal | None
    minimum_charge: Decimal | None
    currency: str | None
    warnings: tuple[PriceWarning, ...] = ()


def domestic_price(
    loaded_km: Decimal | int, empty_km: Decimal | int, rate: CarrierRate | None
) -> DomesticPrice:
    """max(domestic km x km price, minimum charge) for ONE Job; a tie is decided by "km"."""
    km = domestic_km(loaded_km, empty_km)
    if rate is None:
        return DomesticPrice(
            domestic_km=km,
            rule=None,
            amount=None,
            km_amount=None,
            km_price=None,
            minimum_charge=None,
            currency=None,
            warnings=(PriceWarning.RATE_MISSING,),
        )
    km_amount = quantize_cents(km * rate.km_price)
    minimum = rate.minimum_charge
    rule = PriceRule.KM if km_amount >= minimum else PriceRule.MINIMUM
    return DomesticPrice(
        domestic_km=km,
        rule=rule,
        amount=km_amount if rule is PriceRule.KM else minimum,
        km_amount=km_amount,
        km_price=rate.km_price,
        minimum_charge=minimum,
        currency=rate.currency,
    )


@dataclass(frozen=True)
class JobKm:
    """A Job's own domestic km and the rate of its carrier on the Job's day (None = missing)."""

    job_ref: str
    loaded_km: Decimal | int
    empty_km: Decimal | int
    rate: CarrierRate | None


@dataclass(frozen=True)
class JobsPrice:
    """Domestic charges of several Jobs (e.g. one trip's). The total covers priced Jobs only."""

    per_job: dict[str, DomesticPrice]
    total: Decimal
    currency: str | None
    missing_rate_jobs: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.missing_rate_jobs


def price_jobs(jobs: Sequence[JobKm]) -> JobsPrice:
    """Price every Job on its own: each Job has its own km and its own minimum (never pooled)."""
    refs = [j.job_ref for j in jobs]
    if len(set(refs)) != len(refs):
        raise ValueError("job_ref must be unique")
    per_job = {j.job_ref: domestic_price(j.loaded_km, j.empty_km, j.rate) for j in jobs}
    currencies = {p.currency for p in per_job.values() if p.currency is not None}
    if len(currencies) > 1:
        # Conversion between currencies belongs to 2B-3d; never add different currencies.
        raise ValueError("jobs priced in different currencies cannot be added up")
    total = sum((p.amount for p in per_job.values() if p.amount is not None), start=Decimal("0.00"))
    return JobsPrice(
        per_job=per_job,
        total=quantize_cents(total),
        currency=next(iter(currencies), None),
        missing_rate_jobs=tuple(ref for ref, p in per_job.items() if p.amount is None),
    )
