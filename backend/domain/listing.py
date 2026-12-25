"""Shared rules for read-only register lists: search terms and paging (rekisterinäkymät).

Pure functions so they can be tested without the database (CLAUDE.md, rule 6).
"""

from dataclasses import dataclass

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_SEARCH_LENGTH = 100
# Deep offsets make the database skip rows one by one; registers never need more than this.
MAX_OFFSET = 100_000

# Escape character for ILIKE patterns; pass as `escape=LIKE_ESCAPE` with `like_pattern`.
LIKE_ESCAPE = "\\"


# A word starts at the start of the text or after one of these.
WORD_SEPARATORS = (" ", "-", "/", "(", ".", ",")


@dataclass(frozen=True)
class SearchPatterns:
    """ILIKE patterns of one search, from the best match to the weakest (D138): the whole text,
    its start, the start of a word in it, and anywhere in it. Use with `escape=LIKE_ESCAPE`."""

    exact: str
    start: str
    word_start: tuple[str, ...]
    contains: str


def search_patterns(term: str | None) -> SearchPatterns | None:
    """The patterns of a search, or None when there is nothing to search."""
    contains = like_pattern(term)
    if contains is None:
        return None
    literal = contains[1:-1]
    return SearchPatterns(
        exact=literal,
        start=f"{literal}%",
        word_start=tuple(f"%{separator}{literal}%" for separator in WORD_SEPARATORS),
        contains=contains,
    )


def like_pattern(term: str | None) -> str | None:
    """Case-insensitive "contains" pattern for ILIKE, or None when there is nothing to search.

    The user's text is matched literally: the LIKE wildcards `%` and `_` and the escape
    character itself are escaped, so "50%" finds "50%" and not everything starting with "50".
    Use with `escape="\\"` in the query.
    """
    if term is None:
        return None
    cleaned = term.strip()
    if not cleaned:
        return None
    escaped = (
        cleaned.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", LIKE_ESCAPE + "%")
        .replace("_", LIKE_ESCAPE + "_")
    )
    return f"%{escaped}%"


def validate_search(value: str) -> str:
    """PostgreSQL refuses NUL in a text parameter."""
    if "\x00" in value:
        raise ValueError("NUL is not allowed")
    return value
