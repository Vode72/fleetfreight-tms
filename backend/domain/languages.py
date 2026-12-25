"""Languages of messages (ISO 639-1). Pure domain module.

A contact person's language is suggested from the country when the country has one usual business
language (D150). Countries with several (Belgium, Switzerland, Luxembourg) and countries not listed
get no suggestion: the user chooses.
"""

_BY_COUNTRY = {
    "AT": "de",
    "BG": "bg",
    "CZ": "cs",
    "DE": "de",
    "DK": "da",
    "EE": "et",
    "ES": "es",
    "FI": "fi",
    "FR": "fr",
    "GB": "en",
    "GR": "el",
    "HR": "hr",
    "HU": "hu",
    "IE": "en",
    "IT": "it",
    "LT": "lt",
    "LV": "lv",
    "NL": "nl",
    "NO": "no",
    "PL": "pl",
    "PT": "pt",
    "RO": "ro",
    "SE": "sv",
    "SI": "sl",
    "SK": "sk",
    "UA": "uk",
}

# Offered as well, though no country above suggests them.
_OTHERS = ("bs", "is", "mk", "ru", "sq", "sr", "tr")

# The languages a form offers, in alphabetical order of the code.
MESSAGE_LANGUAGES: tuple[str, ...] = tuple(sorted({*_BY_COUNTRY.values(), *_OTHERS}))


def usual_language(country: str | None) -> str | None:
    """The country's usual business language, or None: the user chooses."""
    return _BY_COUNTRY.get(country) if country is not None else None
