import pytest

from domain.credit import available_credit_cents, credit_exceeded


def test_available_credit_is_derived() -> None:
    # 10 000 EUR limit, 3 000 EUR open invoices, 2 500 EUR uninvoiced orders.
    assert available_credit_cents(1_000_000, 300_000, 250_000) == 450_000


def test_no_limit_means_no_check() -> None:
    assert available_credit_cents(None, 300_000, 250_000) is None
    assert not credit_exceeded(None, 10**12, 10**12)


def test_exceeded_only_above_the_limit() -> None:
    assert not credit_exceeded(500_000, 300_000, 200_000)  # exactly used up
    assert credit_exceeded(500_000, 300_000, 200_001)
    assert available_credit_cents(500_000, 300_000, 200_001) == -1


def test_zero_limit_allows_nothing_open() -> None:
    assert not credit_exceeded(0, 0, 0)
    assert credit_exceeded(0, 0, 1)


@pytest.mark.parametrize(("limit", "invoices", "orders"), [(-1, 0, 0), (0, -1, 0), (0, 0, -1)])
def test_negative_amounts_are_rejected(limit: int, invoices: int, orders: int) -> None:
    with pytest.raises(ValueError):
        available_credit_cents(limit, invoices, orders)
