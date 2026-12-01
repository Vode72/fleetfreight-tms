"""Money conversions (rule 3, D28). Pure domain module.

The database stores money as integers: sums as `*_cents` (x 100) and unit prices and percentages
as `*_e4` (x 10 000). Calculation uses `Decimal` with ROUND_HALF_UP; the API speaks euros (or the
row's own currency). Every conversion between the stored integers and `Decimal` goes through this
module: no `float` and no `round()` with money anywhere.
"""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
E4 = Decimal("0.0001")
_CENTS_PER_UNIT = 100
_E4_PER_UNIT = 10_000


def _require_int(value: int, name: str) -> None:
    # bool is an int subclass; a flag is never an amount.
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")


def _require_decimal(value: Decimal) -> None:
    if not isinstance(value, Decimal):
        raise TypeError("money must be a Decimal, never a float")
    if not value.is_finite():
        raise ValueError("money must be finite")


def quantize_cents(value: Decimal) -> Decimal:
    """Round a sum to whole cents, ROUND_HALF_UP."""
    _require_decimal(value)
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def cents_to_decimal(cents: int) -> Decimal:
    """Stored `*_cents` -> sum (e.g. 15000 -> Decimal('150.00'))."""
    _require_int(cents, "cents")
    return (Decimal(cents) / _CENTS_PER_UNIT).quantize(CENT)


def decimal_to_cents(value: Decimal) -> int:
    """Sum -> stored `*_cents`, rounded ROUND_HALF_UP to whole cents."""
    return int(quantize_cents(value) * _CENTS_PER_UNIT)


def e4_to_decimal(e4: int) -> Decimal:
    """Stored `*_e4` -> unit price or percentage (e.g. 12000 -> Decimal('1.2000'))."""
    _require_int(e4, "e4")
    return (Decimal(e4) / _E4_PER_UNIT).quantize(E4)


def decimal_to_e4(value: Decimal) -> int:
    """Unit price or percentage -> stored `*_e4`, rounded ROUND_HALF_UP to four decimals."""
    _require_decimal(value)
    return int(value.quantize(E4, rounding=ROUND_HALF_UP) * _E4_PER_UNIT)
