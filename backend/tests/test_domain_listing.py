"""Search terms for the register lists (domain.listing)."""

import pytest

from domain.listing import like_pattern, search_patterns


@pytest.mark.parametrize("term", [None, "", "   ", "\t\n"])
def test_empty_term_means_no_search(term: str | None) -> None:
    assert like_pattern(term) is None


def test_term_is_trimmed_and_wrapped_for_contains() -> None:
    assert like_pattern("  ABC-1 ") == "%ABC-1%"


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("50%", "%50\\%%"),
        ("A_B", "%A\\_B%"),
        ("C:\\x", "%C:\\\\x%"),
        ("%_", "%\\%\\_%"),
    ],
)
def test_wildcards_are_matched_literally(term: str, expected: str) -> None:
    assert like_pattern(term) == expected


def test_search_patterns_go_from_the_best_match_to_any_match() -> None:
    patterns = search_patterns("  10% ")
    assert patterns is not None
    assert patterns.exact == "10\\%"
    assert patterns.start == "10\\%%"
    assert patterns.word_start[:2] == ("% 10\\%%", "%-10\\%%")
    assert patterns.contains == like_pattern("10%")
    assert search_patterns("  ") is None and search_patterns(None) is None
