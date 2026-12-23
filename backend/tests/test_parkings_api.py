"""Secure truck parking search: GET /parkings and /parkings/{id} (D114, part 1)."""

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.parkings import router as parkings_router
from db.models import User
from domain.roles import Role
from tests.conftest import PASSWORD

pytestmark = pytest.mark.usefixtures("clean_registers")

# A fixed moment when the parkings' day (Europe/Berlin) is already the next one after UTC's, so the
# tests do not depend on the machine's date or time zone, and prove whose day is used.
NOW = datetime(2026, 6, 15, 22, 30, tzinfo=UTC)
TODAY = date(2026, 6, 16)


class _FixedClock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
        return NOW.astimezone(tz)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parkings_router, "datetime", _FixedClock)


def _insert(engine: Engine, table: str, returning: str = "id", **values: Any) -> Any:
    columns = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    with engine.begin() as conn:
        sql = f"INSERT INTO {table} ({columns}) VALUES ({params}) RETURNING {returning}"
        return conn.execute(text(sql), values).scalar()


def _parking(
    engine: Engine,
    name: str,
    lat: str | None = None,
    lon: str | None = None,
    *,
    country: str = "DE",
    timezone: str = "Europe/Berlin",
    booking_required: bool = False,
    **details: Any,
) -> uuid.UUID:
    location_id = _insert(
        engine,
        "locations",
        type="parking",
        name=name,
        country=country,
        timezone=timezone,
        latitude=lat,
        longitude=lon,
        booking_required=booking_required,
    )
    _insert(engine, "parking_details", returning="location_id", location_id=location_id, **details)
    return uuid.UUID(str(location_id))


def _cert(
    engine: Engine, location_id: uuid.UUID, scheme: str, level: str, start: int, end: int | None
) -> None:
    _insert(
        engine,
        "parking_certifications",
        location_id=location_id,
        scheme=scheme,
        level=level,
        valid_from=TODAY + timedelta(days=start),
        valid_until=None if end is None else TODAY + timedelta(days=end),
    )


def _sign_in(client: TestClient, add_user: Callable[..., User], role: Role = Role.VIEWER) -> None:
    user = add_user(email=f"{role.value}@demo.example.com", role=role)
    response = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 204


def _names(body: dict[str, Any]) -> list[str]:
    return [item["name"] for item in body["items"]]


@pytest.fixture
def parkings(test_engine: Engine) -> dict[str, uuid.UUID]:
    lubeck = _parking(
        test_engine,
        "Demo Parking Lübeck",
        "53.920000",
        "10.800000",
        spaces=120,
        night_price_cents=2500,
        price_currency="EUR",
        reefer_plug_count=20,
        trailer_drop_allowed=True,
        adr_vehicles_allowed=False,
        booking_possible=True,
        services=["shower", "toilet", "security_staff"],
    )
    _cert(test_engine, lubeck, "eu_sspa", "gold", -100, 400)
    hamburg = _parking(
        test_engine,
        "Demo Parking Hamburg",
        "53.550000",
        "10.000000",
        spaces=40,
        reefer_plug_count=None,
        adr_vehicles_allowed=None,
        services=["toilet"],
    )
    _cert(test_engine, hamburg, "tapa_psr", "level_3", -100, None)
    gdansk = _parking(
        test_engine,
        "Demo Parking Gdańsk",
        "54.340000",
        "18.600000",
        country="PL",
        night_price_cents=6000,
        price_currency="PLN",
        reefer_plug_count=4,
        services=["shower"],
    )
    # expired yesterday: not certified today
    _cert(test_engine, gdansk, "tapa_psr", "level_1", -500, -1)
    nowhere = _parking(test_engine, "Demo Parking Nowhere", reefer_plug_count=50)
    return {"lubeck": lubeck, "hamburg": hamburg, "gdansk": gdansk, "nowhere": nowhere}


# --- access


@pytest.mark.parametrize("path", ["/parkings", f"/parkings/{uuid.uuid4()}"])
def test_search_requires_a_session(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("role", list(Role))
def test_every_role_can_search(
    client: TestClient, add_user: Callable[..., User], role: Role
) -> None:
    _sign_in(client, add_user, role)
    response = client.get("/parkings")
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
        "unknown_count": 0,
    }


# --- search


def test_lists_all_active_parkings_by_name(
    client: TestClient,
    add_user: Callable[..., User],
    parkings: dict[str, uuid.UUID],
    test_engine: Engine,
) -> None:
    _insert(
        test_engine,
        "locations",
        type="depot",
        name="Demo Depot",
        country="FI",
        timezone="Europe/Helsinki",
    )
    archived = _parking(test_engine, "Demo Parking Archived")
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE locations SET archived_at = now() WHERE id = :i"), {"i": archived}
        )
    _sign_in(client, add_user)
    body = client.get("/parkings").json()
    assert _names(body) == [
        "Demo Parking Gdańsk",
        "Demo Parking Hamburg",
        "Demo Parking Lübeck",
        "Demo Parking Nowhere",
    ]
    lubeck = body["items"][2]
    assert lubeck["night_price"] == "25.00" and lubeck["price_currency"] == "EUR"
    assert lubeck["certificates"] == [{"scheme": "eu_sspa", "level": "gold"}]
    assert lubeck["services"] == ["security_staff", "shower", "toilet"]
    assert lubeck["has_coordinates"] is True and lubeck["distance_km"] is None
    assert lubeck["checked_from"] == lubeck["checked_until"] == TODAY.isoformat()
    nowhere = body["items"][3]
    assert nowhere["has_coordinates"] is False and nowhere["latitude"] is None
    # Gdańsk's only certificate expired yesterday
    assert body["items"][0]["certificates"] == []


def test_the_default_day_is_each_parkings_own(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _parking(test_engine, "Demo Parking Berlin")
    _parking(test_engine, "Demo Parking Lisboa", country="PT", timezone="Europe/Lisbon")
    _sign_in(client, add_user)
    items = client.get("/parkings").json()["items"]
    assert [i["checked_from"] for i in items] == ["2026-06-16", "2026-06-15"]


def test_certificate_filter_either_scheme(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    body = client.get(
        "/parkings", params={"eu_sspa_min": "silver", "tapa_psr_min": "level_3"}
    ).json()
    assert _names(body) == ["Demo Parking Hamburg", "Demo Parking Lübeck"]
    assert [i["matched_schemes"] for i in body["items"]] == [["tapa_psr"], ["eu_sspa"]]
    assert client.get("/parkings", params={"eu_sspa_min": "platinum"}).json()["total"] == 0
    # a level of the wrong scheme is rejected
    assert client.get("/parkings", params={"eu_sspa_min": "level_1"}).status_code == 422


def test_certificate_must_hold_for_the_whole_stop(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    params = {"eu_sspa_min": "bronze", "on": (TODAY + timedelta(days=399)).isoformat()}
    assert _names(client.get("/parkings", params=params).json()) == ["Demo Parking Lübeck"]
    params["on_until"] = (TODAY + timedelta(days=401)).isoformat()
    assert client.get("/parkings", params=params).json()["total"] == 0
    # a past stop sees the then-valid Gdańsk certificate
    past = {"tapa_psr_min": "level_1", "on": (TODAY - timedelta(days=2)).isoformat()}
    assert _names(client.get("/parkings", params=past).json()) == ["Demo Parking Gdańsk"]


@pytest.mark.parametrize(
    "params",
    [
        {"on_until": TODAY.isoformat()},
        {"on": TODAY.isoformat(), "on_until": (TODAY - timedelta(days=1)).isoformat()},
        {"on": TODAY.isoformat(), "on_until": (TODAY + timedelta(days=20)).isoformat()},
        {"lat": "54"},
        {"radius_km": "10"},
        {"lat": "91", "lon": "0"},
        {"country": "de"},
        {"min_spaces": "0"},
    ],
)
def test_invalid_search(
    client: TestClient, add_user: Callable[..., User], params: dict[str, str]
) -> None:
    _sign_in(client, add_user)
    assert client.get("/parkings", params=params).status_code == 422


def test_unknown_values_are_counted_not_matched(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    body = client.get("/parkings", params={"min_reefer_plugs": 5}).json()
    # Hamburg has no plug count recorded; Gdańsk surely has too few
    assert _names(body) == ["Demo Parking Lübeck", "Demo Parking Nowhere"]
    assert body["unknown_count"] == 1
    adr = client.get("/parkings", params={"adr": "true"}).json()
    assert adr["total"] == 0 and adr["unknown_count"] == 3


def test_services_and_flags(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    body = client.get("/parkings", params=[("services", "shower"), ("services", "toilet")]).json()
    assert _names(body) == ["Demo Parking Lübeck"]
    assert _names(client.get("/parkings", params={"bookable": "true"}).json()) == [
        "Demo Parking Lübeck"
    ]
    assert _names(client.get("/parkings", params={"country": "PL"}).json()) == [
        "Demo Parking Gdańsk"
    ]


def test_distance_search_orders_nearest_first(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    # a point near Lübeck; Hamburg is about 70 km away, Gdańsk far
    params = {"lat": "53.90", "lon": "10.70", "radius_km": "100"}
    body = client.get("/parkings", params=params).json()
    assert _names(body) == ["Demo Parking Lübeck", "Demo Parking Hamburg"]
    distances = [float(i["distance_km"]) for i in body["items"]]
    assert distances[0] < 10 < 40 < distances[1] < 100
    # the place without coordinates may or may not be inside: unknown
    assert body["unknown_count"] == 1
    # without a radius every place is listed, nearest first and the unlocated last
    everything = client.get("/parkings", params={"lat": "53.90", "lon": "10.70"}).json()
    assert _names(everything)[-1] == "Demo Parking Nowhere"
    assert everything["items"][-1]["distance_km"] is None


def test_paging(
    client: TestClient, add_user: Callable[..., User], parkings: dict[str, uuid.UUID]
) -> None:
    _sign_in(client, add_user)
    body = client.get("/parkings", params={"limit": 2, "offset": 1}).json()
    assert body["total"] == 4 and _names(body) == ["Demo Parking Hamburg", "Demo Parking Lübeck"]


def test_country_risk_level(
    client: TestClient,
    add_user: Callable[..., User],
    parkings: dict[str, uuid.UUID],
    test_engine: Engine,
) -> None:
    _sign_in(client, add_user)
    first = TODAY.replace(day=1)
    for back in range(1, 4):
        index = first.year * 12 + first.month - 1 - back
        month = date(index // 12, index % 12 + 1, 1)
        report = _insert(
            test_engine,
            "cargo_crime_reports",
            source_name="Demo source",
            report_month=month,
            source_url="https://example.com/report",
            checked_on=TODAY,
        )
        _insert(
            test_engine,
            "cargo_crime_counts",
            returning="country",
            report_id=report,
            country="DE",
            incident_count=50,
        )
    # a region row does not raise the country (only country-wide rows do)
    _insert(
        test_engine,
        "risk_areas",
        country="PL",
        region="PL-22",
        level=5,
        source_type="expert_estimate",
        basis="Demo estimate",
        checked_on=TODAY,
        valid_from=TODAY - timedelta(days=30),
    )
    levels = {i["name"]: i["country_risk_level"] for i in client.get("/parkings").json()["items"]}
    # median 50 per month -> level 3 with the default thresholds (10, 40, 100, 200)
    assert levels["Demo Parking Lübeck"] == 3
    # Poland: nothing country-wide known -> unknown, not low
    assert levels["Demo Parking Gdańsk"] is None


# --- detail


def test_detail_shows_certificate_history(
    client: TestClient,
    add_user: Callable[..., User],
    parkings: dict[str, uuid.UUID],
    test_engine: Engine,
) -> None:
    _cert(test_engine, parkings["gdansk"], "tapa_psr", "level_2", 0, None)
    _sign_in(client, add_user)
    body = client.get(f"/parkings/{parkings['gdansk']}").json()
    assert body["name"] == "Demo Parking Gdańsk"
    assert [(p["level"], p["valid_until"]) for p in body["certificate_periods"]] == [
        ("level_2", None),
        ("level_1", (TODAY - timedelta(days=1)).isoformat()),
    ]
    assert body["certificates"] == [{"scheme": "tapa_psr", "level": "level_2"}]
    assert body["night_price"] == "60.00" and body["price_currency"] == "PLN"


def test_detail_of_unknown_or_other_place_is_404(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    depot = _insert(
        test_engine, "locations", type="depot", name="Demo Depot", country="FI", timezone="UTC"
    )
    _sign_in(client, add_user)
    assert client.get(f"/parkings/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/parkings/{depot}").status_code == 404
