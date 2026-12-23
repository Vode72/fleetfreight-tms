"""Country codes. Pure domain module (no framework or database imports).

Only the ISO 3166-1 alpha-2 *format* is checked (two uppercase ASCII letters). The module does
not carry a country list: the countries that matter for road rules are reference data in the
`countries` table (2B-3a, D84), and customs areas get a table of their own (2B-3c).
"""

import re
from functools import cache
from importlib.resources import files

_COUNTRY_RE = re.compile(r"[A-Z]{2}")


def validate_country(value: str) -> str:
    if not _COUNTRY_RE.fullmatch(value):
        raise ValueError("country must be an ISO 3166-1 alpha-2 code (two uppercase letters)")
    return value


@cache
def _zones_by_country() -> dict[str, tuple[str, ...]]:
    """Country -> its IANA time zones, from the time zone database's own table."""
    table = (files("tzdata") / "zoneinfo" / "zone.tab").read_text(encoding="utf-8")
    zones: dict[str, tuple[str, ...]] = {}
    for line in table.splitlines():
        if line and not line.startswith("#"):
            country, _, zone = line.split("\t")[:3]
            zones[country] = (*zones.get(country, ()), zone)
    return zones


def only_time_zone(country: str) -> str | None:
    """The country's time zone when it has just one, else None: the user chooses (D148)."""
    zones = _zones_by_country().get(country, ())
    return zones[0] if len(zones) == 1 else None
