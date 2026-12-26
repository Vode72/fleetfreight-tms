"""Trip codes (D146). Pure domain module.

One running series `TR-000123`, also the reference of the transport order. Given at the first
confirmation and never changed: a correction gives no new code. The number is reserved with a
row lock in the confirming transaction (`db/trip_codes.py`), so the series has no gaps.
"""

SERIES = "TR"
TRIP_CODE_PATTERN = r"^TR-[0-9]{6,}$"
MIN_DIGITS = 6


def format_trip_code(number: int) -> str:
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("number must be an int")
    if number < 1:
        raise ValueError("a trip number starts from 1")
    return f"{SERIES}-{number:0{MIN_DIGITS}d}"
