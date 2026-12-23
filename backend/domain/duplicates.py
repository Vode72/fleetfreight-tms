"""Likely duplicates of a new customer or place (D148). Pure domain module.

A warning, never a refusal: two companies may share a building, and a group's companies look
alike. Reasons, the surest first: the same national business ID, nearly the same name (letter
case, spaces, punctuation and the company form are ignored) and the same street address in the
same city. The same postal code only raises a match; alone it says nothing.

Exactly the same name is another matter: the database refuses it.
"""

import re
import unicodedata
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

# The user chooses from a short list.
MAX_MATCHES = 10

# Company forms of the countries we drive in, as `_words` splits them ("Sp. z o.o." -> "sp z o o").
_ONE_WORD_FORMS = (
    "oyj oy ky ay tmi osk ab hb kb abp as asa ans aps gmbh ag kg ohg ug se eg ltd limited"
    " llc inc plc corp co ou sia uab bv nv sa sas sarl srl spa sro doo"
)
_COMPANY_FORMS: tuple[tuple[str, ...], ...] = (
    ("gmbh", "co", "kg"),
    ("sp", "z", "o", "o"),
    ("sp", "zoo"),
    ("spol", "s", "r", "o"),
    ("s", "r", "o"),
    ("s", "r", "l"),
    ("s", "p", "a"),
    ("s", "a", "r", "l"),
    ("d", "o", "o"),
    ("a", "s"),
    ("b", "v"),
    ("n", "v"),
    ("s", "a"),
    *((form,) for form in _ONE_WORD_FORMS.split()),
)


class DuplicateReason(StrEnum):
    BUSINESS_ID = "business_id"
    NAME = "name"
    ADDRESS = "address"


@dataclass(frozen=True)
class Party:
    """What is compared of a customer or a place; a place has no business ID."""

    name: str
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None
    business_id: str | None = None


@dataclass(frozen=True)
class Match:
    id: uuid.UUID
    reasons: tuple[DuplicateReason, ...]


# Letters that have no decomposition into a base letter and a mark.
_LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "æ": "ae", "œ": "oe"})


def _words(value: str) -> tuple[str, ...]:
    """Words without letter case and diacritics: they are often missing in foreign orders."""
    plain = unicodedata.normalize("NFKD", value.casefold().translate(_LETTERS))
    return tuple(re.findall(r"\w+", "".join(c for c in plain if not unicodedata.combining(c))))


def name_key(name: str) -> str:
    """The name without letter case, spaces, punctuation and the company form at either end."""
    words = _words(name)
    changed = True
    while changed:
        changed = False
        for form in _COMPANY_FORMS:
            size = len(form)
            if len(words) <= size:
                continue  # a name that is only a company form stays as it is
            if words[-size:] == form:
                words, changed = words[:-size], True
                break
            if words[:size] == form:
                words, changed = words[size:], True
                break
    return "".join(words)


def _key(value: str | None) -> str:
    return "".join(_words(value or ""))


@dataclass(frozen=True)
class _Keys:
    """The comparable form of a party."""

    name: str
    business_id: str
    street: str
    city: str
    country: str | None
    postal_code: str


def _keys(party: Party) -> _Keys:
    return _Keys(
        name=name_key(party.name),
        business_id=_key(party.business_id),
        street=_key(party.street),
        city=_key(party.city),
        country=party.country,
        postal_code=_key(party.postal_code),
    )


def _reasons(new: _Keys, old: _Keys) -> tuple[DuplicateReason, ...]:
    reasons = []
    if new.business_id and new.business_id == old.business_id:
        reasons.append(DuplicateReason.BUSINESS_ID)
    if new.name and new.name == old.name:
        reasons.append(DuplicateReason.NAME)
    if (
        new.street
        and new.city
        and (new.street, new.city, new.country) == (old.street, old.city, old.country)
    ):
        reasons.append(DuplicateReason.ADDRESS)
    return tuple(reasons)


def match_reasons(new: Party, existing: Party) -> tuple[DuplicateReason, ...]:
    return _reasons(_keys(new), _keys(existing))


def find_duplicates(new: Party, existing: Iterable[tuple[uuid.UUID, Party]]) -> list[Match]:
    """The likely duplicates, the surest first, at most MAX_MATCHES."""
    order = list(DuplicateReason)
    wanted = _keys(new)
    found = []
    for row_id, party in existing:
        old = _keys(party)
        reasons = _reasons(wanted, old)
        if not reasons:
            continue
        same_postal = bool(wanted.postal_code) and wanted.postal_code == old.postal_code
        rank = (order.index(reasons[0]), -len(reasons), not same_postal, party.name.casefold())
        found.append((rank, str(row_id), Match(row_id, reasons)))
    return [match for _, _, match in sorted(found, key=lambda f: f[:2])][:MAX_MATCHES]


def unseen(matches: Iterable[Match], accepted: Iterable[uuid.UUID]) -> bool:
    """Whether there is a match the user has not been shown: "save anyway" covers only those."""
    return bool({match.id for match in matches} - set(accepted))
