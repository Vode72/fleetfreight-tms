"""domain.money: integer storage <-> Decimal, ROUND_HALF_UP (rule 3, D28)."""

from decimal import Decimal

import pytest

from domain.money import (
    cents_to_decimal,
    decimal_to_cents,
    decimal_to_e4,
    e4_to_decimal,
    quantize_cents,
)


def test_cents_round_trip() -> None:
    assert cents_to_decimal(15000) == Decimal("150.00")
    assert str(cents_to_decimal(15000)) == "150.00"
    assert cents_to_decimal(-1) == Decimal("-0.01")
    assert decimal_to_cents(Decimal("150.00")) == 15000
    assert decimal_to_cents(cents_to_decimal(123456)) == 123456


def test_e4_round_trip() -> None:
    assert e4_to_decimal(12000) == Decimal("1.2")
    assert str(e4_to_decimal(12000)) == "1.2000"
    assert decimal_to_e4(Decimal("1.20")) == 12000
    assert decimal_to_e4(e4_to_decimal(98765)) == 98765


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.005", "0.01"),
        ("0.0049", "0.00"),
        ("2.675", "2.68"),  # the float 2.675 would round down; Decimal does not
        ("-0.005", "-0.01"),  # half away from zero
    ],
)
def test_half_up(value: str, expected: str) -> None:
    assert quantize_cents(Decimal(value)) == Decimal(expected)


def test_e4_half_up() -> None:
    assert decimal_to_e4(Decimal("1.23455")) == 12346
    assert decimal_to_e4(Decimal("1.23454")) == 12345


def test_float_and_bool_are_refused() -> None:
    with pytest.raises(TypeError):
        decimal_to_cents(1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        cents_to_decimal(1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        e4_to_decimal(True)
    with pytest.raises(ValueError):
        quantize_cents(Decimal("NaN"))
