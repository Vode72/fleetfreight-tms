"""Order codes (T1, D130). Pure domain module.

One running series of the form `FF-000123`, given at confirmation (draft -> open, D131) or at
the acceptance of a quote or a received order (D124), and never changed afterwards. The number
is reserved from the counter table with a row lock in the confirming transaction, so the series
has no gaps (the reservation itself is `db/order_codes.py`; this module has no database).
"""

import re

SERIES = "FF"
# At least six digits; the number grows past six digits when the series gets that long.
ORDER_CODE_PATTERN = r"^FF-[0-9]{6,}$"
MIN_DIGITS = 6


def format_order_code(number: int) -> str:
    """`FF-000001` for 1; the width grows with the number."""
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("number must be an int")
    if number < 1:
        raise ValueError("an order number starts from 1")
    return f"{SERIES}-{number:0{MIN_DIGITS}d}"


def is_valid_order_code(value: str) -> bool:
    return re.fullmatch(ORDER_CODE_PATTERN, value) is not None


def parse_order_code(value: str) -> int:
    """The number of an order code; ValueError for a malformed code."""
    if not is_valid_order_code(value):
        raise ValueError(f"not an order code: {value!r}")
    return int(value[len(SERIES) + 1 :])
