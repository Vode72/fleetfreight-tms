import pytest

from domain.directions import DIRECTION_ENDS, OrderDirection, order_direction


@pytest.mark.parametrize(
    ("pickup", "delivery", "direction"),
    [
        ("FI", "DE", OrderDirection.EXPORT),
        ("DE", "FI", OrderDirection.IMPORT),
        ("FI", "FI", OrderDirection.DOMESTIC),
        ("DE", "DE", OrderDirection.FOREIGN),  # neither end in the home country
        ("SE", "DE", OrderDirection.FOREIGN),
        ("FI", "AX", OrderDirection.DOMESTIC),  # Åland is part of Finland
        ("AX", "FI", OrderDirection.DOMESTIC),
        ("AX", "AX", OrderDirection.DOMESTIC),
        ("AX", "SE", OrderDirection.EXPORT),
        (None, "FI", None),
        ("FI", None, None),
        (None, None, None),
    ],
)
def test_the_direction_follows_the_countries(
    pickup: str | None, delivery: str | None, direction: OrderDirection | None
) -> None:
    assert order_direction(pickup, delivery) is direction


def test_every_direction_has_its_own_ends() -> None:
    assert set(DIRECTION_ENDS) == set(OrderDirection)
    assert len(set(DIRECTION_ENDS.values())) == 4
