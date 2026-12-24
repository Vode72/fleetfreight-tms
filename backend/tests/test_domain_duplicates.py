import uuid

import pytest

from domain.countries import only_time_zone
from domain.duplicates import (
    MAX_MATCHES,
    DuplicateReason,
    Match,
    Party,
    find_duplicates,
    match_reasons,
    name_key,
    unseen,
)

BUSINESS_ID, VAT_ID, NAME, ADDRESS = DuplicateReason


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Demo Paper Oy", "demo paper"),
        ("Demo Paper Oy", "DEMO  PAPER OYJ"),
        ("Demo Paper Oy", "Oy Demo-Paper Ab"),
        ("Demo Papier GmbH & Co. KG", "Demo Papier"),
        ("Demo Transport Sp. z o.o.", "Demo Transport"),
        ("Demo Norge A/S", "Demo Norge AS"),
        ("Demo Hölmö Oy", "demo holmo"),
        ("Demo Sørensen d.o.o.", "Demo Sorensen"),
        ("Demo Transports S.à r.l.", "Demo Transports"),
    ],
)
def test_the_same_name_in_another_form(one: str, other: str) -> None:
    assert name_key(one) == name_key(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [("Demo Paper Oy", "Demo Papier Oy"), ("Demo Paper", "Demo Paper Turku"), ("Oy", "Ab")],
)
def test_different_names_stay_different(one: str, other: str) -> None:
    assert name_key(one) != name_key(other)


def test_the_reasons_of_a_match() -> None:
    old = Party("Demo Paper Oy", "Demo Street 1", "40100", "Jyväskylä", "FI", "DEMO-FI-0101")
    assert match_reasons(Party("Demo X", business_id="demo fi 0101"), old) == (BUSINESS_ID,)
    assert match_reasons(Party("demo paper"), old) == (NAME,)
    moved = Party("Demo X", "demo street 1 ", None, "JYVÄSKYLÄ", "FI")
    assert match_reasons(moved, old) == (ADDRESS,)
    # the same street in another city or country, a city or a postal code alone say nothing
    for other in (
        Party("Demo X", "Demo Street 1", "40100", "Turku", "FI"),
        Party("Demo X", "Demo Street 1", "40100", "Jyväskylä", "SE"),
        Party("Demo X", None, "40100", "Jyväskylä", "FI"),
        Party("Demo X"),
    ):
        assert match_reasons(other, old) == ()
    # empty fields on both sides are no match
    assert match_reasons(Party("Demo X"), Party("Demo Y")) == ()


def _named(name: str, city: str | None = None) -> Party:
    return Party(name, city=city)


@pytest.mark.parametrize(
    ("one", "other", "customer", "site"),
    [
        # the city at the end is ignored, also when only one row tells it
        (_named("Demo Paper Oy"), _named("Demo Paper Oy Tampere", "Tampere"), True, True),
        (_named("Demo Paper", "Tampere"), _named("Demo Paper Oy, TAMPERE"), True, True),
        (_named("Demo Paper Tampere Oy", "Tampere"), _named("Demo Paper", "Tampere"), True, True),
        (_named("Demo AS Mo i Rana", "Mo i Rana"), _named("Demo"), True, True),
        # a chain: one customer, but a site in each city
        (_named("Demo Paper Turku", "Turku"), _named("Demo Paper Kuopio", "Kuopio"), True, False),
        (_named("Demo Paper", "Turku"), _named("Demo Paper Oy", "Kuopio"), True, False),
        # an unknown city, a city in the middle and a name that is only a city stay
        (_named("Demo Paper Turku"), _named("Demo Paper"), False, False),
        (_named("Demo Turku Paper", "Turku"), _named("Demo Paper", "Turku"), False, False),
        (_named("Turku", "Turku"), _named("Demo", "Turku"), False, False),
    ],
)
def test_the_city_at_the_end_of_a_name(
    one: Party, other: Party, customer: bool, site: bool
) -> None:
    for new, old in ((one, other), (other, one)):
        assert match_reasons(new, old) == ((NAME,) if customer else ())
        assert match_reasons(new, old, sites=True) == ((NAME,) if site else ())


def test_the_vat_id_and_the_finnish_business_id() -> None:
    def party(name: str, country: str = "FI", **kw: str) -> Party:
        return Party(name, country=country, **kw)

    vat = party("Demo X", vat_id="FI12345678")
    assert match_reasons(vat, party("Demo Y", vat_id="FI 12345678")) == (VAT_ID,)
    business = party("Demo Y", business_id="1234567-8")
    assert match_reasons(vat, business) == match_reasons(business, vat) == (BUSINESS_ID,)
    # another country's business ID may have the same digits
    assert match_reasons(vat, party("Demo Y", "SE", business_id="1234567-8")) == ()
    assert match_reasons(party("Demo X", "SE", vat_id="SE12345678"), business) == ()
    assert match_reasons(party("Demo X", vat_id="FI"), party("Demo Y")) == ()


def test_the_surest_matches_come_first_and_the_postal_code_raises() -> None:
    ids = [uuid.UUID(int=i) for i in range(4)]
    new = Party("Demo Paper", "Demo Street 1", "40100", "Jyväskylä", "FI", "1")
    rows = [
        (ids[0], Party("Demo Paper Oy")),
        (ids[1], Party("Demo Paper Ab", postal_code="40100")),
        (ids[2], Party("Demo Other", business_id="1")),
        (ids[3], Party("Demo Unrelated")),
    ]
    assert [m.id for m in find_duplicates(new, rows)] == [ids[2], ids[1], ids[0]]
    many = [(uuid.UUID(int=i), Party("Demo Paper Oy")) for i in range(20)]
    assert len(find_duplicates(new, many)) == MAX_MATCHES


def test_only_matches_already_shown_are_accepted() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    matches = [Match(a, (NAME,)), Match(b, (NAME,))]
    assert unseen(matches, [a])
    assert not unseen(matches, [a, b])
    assert not unseen([], [])


def test_a_country_with_one_time_zone_has_a_suggestion() -> None:
    assert only_time_zone("NO") == "Europe/Oslo"
    assert only_time_zone("AX") == "Europe/Mariehamn"
    assert only_time_zone("PT") is None  # several
    assert only_time_zone("XX") is None
