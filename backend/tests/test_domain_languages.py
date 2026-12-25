import pytest

from domain.languages import MESSAGE_LANGUAGES, usual_language
from domain.parties import validate_language


@pytest.mark.parametrize(
    ("country", "language"),
    [("FI", "fi"), ("SE", "sv"), ("AT", "de"), ("PL", "pl"), ("IE", "en")],
)
def test_a_country_with_one_usual_language(country: str, language: str) -> None:
    assert usual_language(country) == language


@pytest.mark.parametrize("country", ["BE", "CH", "LU", "US", None])
def test_no_suggestion_when_the_user_must_choose(country: str | None) -> None:
    assert usual_language(country) is None


def test_the_offered_languages_are_valid_and_sorted() -> None:
    assert list(MESSAGE_LANGUAGES) == sorted(set(MESSAGE_LANGUAGES))
    assert {"en", "fi", "sv", "de", "pl", "lt"} <= set(MESSAGE_LANGUAGES)
    for language in MESSAGE_LANGUAGES:
        assert validate_language(language) == language
