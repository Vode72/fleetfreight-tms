"""Hints from free text (T25). Pure domain module.

People write things into notes and instructions that belong in a field: a temperature, a booked
time, a reference, an email address. This module only finds them, so the order validation can
warn ("the text mentions a temperature but the order has no temperature requirement"); it never
changes anything (rule 8) and a hint is never an error.

An email address is masked in the excerpt (`d***@demo.example.com`).

Patterns are bounded on purpose (no nested quantifiers, every run capped), and the scanned text
is cut at `MAX_SCANNED_CHARS`, so a very long text cannot make a match slow.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

MAX_SCANNED_CHARS = 20_000


class HintKind(StrEnum):
    TEMPERATURE = "temperature"
    APPOINTMENT = "appointment"
    REFERENCE = "reference"
    # A loading or unloading reference named as such (D138): it belongs in its own field.
    PICKUP_REFERENCE = "pickup_reference"
    DELIVERY_REFERENCE = "delivery_reference"
    EMAIL = "email"


@dataclass(frozen=True)
class Hint:
    kind: HintKind
    # The matched piece of text, for showing it to the user.
    excerpt: str


# 18 C, +2...+8 C, -18 deg C, 2-8 C, 2 to 8 C; a unit letter C must end the word. The minus sign,
# the en dash, the ellipsis and the degree signs are built from code points: source files keep
# ASCII-only patterns.
_MINUS = chr(0x2212)
_EN_DASH = chr(0x2013)
_ELLIPSIS = chr(0x2026)
_DEGREE = chr(0x00B0) + chr(0x00BA)
_TEMPERATURE_VALUE = rf"[-+{_MINUS}]?[0-9]{{1,2}}(?:[.,][0-9])?"
_TEMPERATURE_RE = re.compile(
    rf"(?<![0-9A-Za-z.,+\-{_MINUS}])"
    rf"(?:{_TEMPERATURE_VALUE}\s{{0,2}}(?:\.{{2,3}}|{_ELLIPSIS}|-|{_EN_DASH}|to)\s{{0,2}})?"
    rf"{_TEMPERATURE_VALUE}\s{{0,2}}(?:[{_DEGREE}]|deg\.?)?\s{{0,2}}C(?![0-9A-Za-z])",
)
_TEMPERATURE_WORDS_RE = re.compile(
    r"\b(?:reefer|thermo|temperature[- ]controlled|chilled|frozen|deep[- ]frozen"
    r"|kylm\w{1,12}|pakaste\w{0,12}|j\w{1,2}hdytet\w{1,12}|l\w{1,2}mp\w{1,2}tila\w{0,8})\b",
    re.IGNORECASE,
)
# "slot" alone is too common (parking slot, slot machine): it counts only next to a clock time
# or a time range, either before it ("slot 8-10", "slot at 08:30") or after it ("14:00 slot").
_CLOCK = r"[0-9]{1,2}(?:[:.][0-9]{2})?"
_APPOINTMENT_RE = re.compile(
    r"\b(?:appointment|booking|booked|time[- ]?slot|aikavaraus|ajanvaraus|varaus\w{0,8}"
    r"|varattu|ajan\s{1,3}varaus|call\s{1,3}before|soita\s{1,3}ennen)\b"
    rf"|\bslot\b[\s:]{{0,3}}(?:(?:at|klo)\s{{1,3}})?{_CLOCK}(?![0-9])"
    rf"|(?<![0-9:.]){_CLOCK}(?:\s{{0,2}}(?:-|{_EN_DASH}|to)\s{{0,2}}{_CLOCK})?\s{{1,3}}slot\b",
    re.IGNORECASE,
)
# A label followed by a token of at least four letters, digits, slashes or hyphens. "PO" counts
# only in capitals (the word "po" is common in other languages) and only with a number.
_REFERENCE_RE = re.compile(
    r"\b(?:ref(?:erence)?|viite(?:numero)?|(?-i:PO)|order\s{0,2}(?:no|nr|number)"
    r"|tilausnumero|tilausnro)\b[\s.:#-]{0,3}(?=[A-Za-z0-9/-]{0,20}[0-9])[A-Za-z0-9][A-Za-z0-9/-]{3,20}",
    re.IGNORECASE,
)
# The loading and the unloading reference by their labels (D138), inflected Finnish forms
# included ("lastausviitteenä"), with the same token. A generic label inside one of these
# ("loading ref 1234") is not a generic reference hint as well. "toimitusviite" and "delivery
# ref" are left to the generic hint: they also name the shipper's delivery note number.
_REFERENCE_TOKEN = r"[\s.:#-]{0,3}(?=[A-Za-z0-9/-]{0,20}[0-9])[A-Za-z0-9][A-Za-z0-9/-]{3,20}"
_PICKUP_REFERENCE_RE = re.compile(
    r"\b(?:(?:lastaus|nouto)viit\w{0,8}|(?:loading|pick[- ]?up|collection)\s{0,2}ref(?:erence)?)"
    rf"\b{_REFERENCE_TOKEN}",
    re.IGNORECASE,
)
_DELIVERY_REFERENCE_RE = re.compile(
    rf"\b(?:purkuviit\w{{0,8}}|unloading\s{{0,2}}ref(?:erence)?)\b{_REFERENCE_TOKEN}",
    re.IGNORECASE,
)
_EMAIL_MASK_KEEP = 1


def _mask_email(address: str) -> str:
    """`dispatch@demo.example.com` -> `d***@demo.example.com`: the excerpt is shown to users and
    may end up in logs, so the person's name part is not repeated in full."""
    local, _, domain = address.partition("@")
    return f"{local[:_EMAIL_MASK_KEEP]}***@{domain}"


# A bounded local part and bounded domain labels keep the scan linear.
_EMAIL_RE = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")


def _generic_reference(text: str, taken: list[tuple[int, int]]) -> re.Match[str] | None:
    """The first generic reference that is not part of a loading or unloading reference."""
    for found in _REFERENCE_RE.finditer(text):
        if not any(start <= found.start() < end for start, end in taken):
            return found
    return None


def scan_free_text(text: str | None) -> list[Hint]:
    """All hints in a text, in the order of their kinds (temperature, appointment, reference,
    loading reference, unloading reference, email); each kind at most once, with its first
    match."""
    if not text:
        return []
    text = text[:MAX_SCANNED_CHARS]
    hints: list[Hint] = []
    match = _TEMPERATURE_RE.search(text) or _TEMPERATURE_WORDS_RE.search(text)
    if match:
        hints.append(Hint(HintKind.TEMPERATURE, match.group().strip()))
    appointment = _APPOINTMENT_RE.search(text)
    if appointment:
        hints.append(Hint(HintKind.APPOINTMENT, appointment.group().strip()))
    pickup = _PICKUP_REFERENCE_RE.search(text)
    delivery = _DELIVERY_REFERENCE_RE.search(text)
    taken = [m.span() for m in (pickup, delivery) if m]
    generic = _generic_reference(text, taken)
    for kind, found in (
        (HintKind.REFERENCE, generic),
        (HintKind.PICKUP_REFERENCE, pickup),
        (HintKind.DELIVERY_REFERENCE, delivery),
    ):
        if found:
            hints.append(Hint(kind, found.group().strip()))
    email = _EMAIL_RE.search(text)
    if email:
        hints.append(Hint(HintKind.EMAIL, _mask_email(email.group().strip())))
    return hints
