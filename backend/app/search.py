"""Search conditions and the order of the results (D138): an exact match, a match from the start,
the start of a word and then any other match. The patterns are the domain's (`domain.listing`)."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import case, literal, null, or_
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


def best_match(
    patterns: SearchPatterns, columns: Mapping[str, Any], *, unless: Sequence[Any]
) -> ColumnElement[Any]:
    """The name of the column that matches best, the first one among equals; NULL when one of
    `unless` matches, or nothing does."""
    levels = ((patterns.exact,), (patterns.start,), patterns.word_start, (patterns.contains,))
    return case(
        (matches(patterns, *unless), null()),
        *(
            (_any_like((column,), *level), literal(name))
            for level in levels
            for name, column in columns.items()
        ),
        else_=null(),
    )
