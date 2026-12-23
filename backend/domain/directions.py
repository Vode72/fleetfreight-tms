"""The direction of an order (D141). Pure domain module.

Derived from the countries of the pickup and the delivery place, never stored: domestic (both in
the home country), export (only the pickup), import (only the delivery) and foreign (neither,
"Ulkomaiden välinen"). An order without both places has no direction yet.

`DIRECTION_ENDS` is the one rule: the order list reads it in its query, the domain function
here for a single order.
"""

from enum import StrEnum

# The company's own country (one in v1). Åland has its own country code in the places but is part
# of Finland; its tax border is a customs matter (D48), not a direction.
HOME_COUNTRIES: frozenset[str] = frozenset({"FI", "AX"})


class OrderDirection(StrEnum):
    EXPORT = "export"
    IMPORT = "import"
    DOMESTIC = "domestic"
    FOREIGN = "foreign"


# Direction -> (pickup in the home country, delivery in the home country).
DIRECTION_ENDS: dict[OrderDirection, tuple[bool, bool]] = {
    OrderDirection.EXPORT: (True, False),
    OrderDirection.IMPORT: (False, True),
    OrderDirection.DOMESTIC: (True, True),
    OrderDirection.FOREIGN: (False, False),
}


def order_direction(
    pickup_country: str | None, delivery_country: str | None
) -> OrderDirection | None:
    """The direction, or None while a place is missing."""
    if pickup_country is None or delivery_country is None:
        return None
    ends = (pickup_country in HOME_COUNTRIES, delivery_country in HOME_COUNTRIES)
    return next(direction for direction, value in DIRECTION_ENDS.items() if value == ends)
