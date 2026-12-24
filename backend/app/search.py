"""Search conditions and the order of the results (D138): an exact match, a match from the start,
the start of a word and then any other match. The patterns are the domain's (`domain.listing`)."""

from typing import Any

from sqlalchemy import case, or_
from sqlalchemy.sql.elements import ColumnElement

from domain.listing import LIKE_ESCAPE, SearchPatterns


def _any_like(columns: tuple[Any, ...], *patterns: str) -> ColumnElement[bool]:
    return or_(*(c.ilike(p, escape=LIKE_ESCAPE) for c in columns for p in patterns))


def matches(patterns: SearchPatterns, *columns: Any) -> ColumnElement[bool]:
    """Any of the columns contains the searched text."""
    return _any_like(columns, patterns.contains)


def match_rank(patterns: SearchPatterns, *columns: Any) -> ColumnElement[int]:
    """The best match among the columns, a sort key: 0 is the best, no match is the last."""
    return case(
        (_any_like(columns, patterns.exact), 0),
        (_any_like(columns, patterns.start), 1),
        (_any_like(columns, *patterns.word_start), 2),
        (_any_like(columns, patterns.contains), 3),
        else_=4,
    )
