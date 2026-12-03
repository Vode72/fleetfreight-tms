"""Read-only register lists: /trucks, /load-units and /terminals (rekisterinäkymät)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from db.models import User
from domain.roles import Role
from tests.conftest import PASSWORD
from tests.test_fleet_db import _body, _trailer, _truck
from tests.test_registers_db import _carrier, _location, _own_carrier

pytestmark = pytest.mark.usefixtures("clean_registers")

ENDPOINTS = ("/trucks", "/load-units", "/terminals")


def _sign_in(client: TestClient, add_user: Callable[..., User], role: Role = Role.VIEWER) -> None:
    user = add_user(email=f"{role.value}@demo.example.com", role=role)
    response = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 204


def _archive(engine: Engine, table: str, row_id: uuid.UUID) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE {table} SET archived_at = now() WHERE id = :id"), {"id": row_id})


def _terminal(engine: Engine, name: str, **kw: Any) -> uuid.UUID:
    values = {"type": "terminal", "loading_docks": 4, "cold_storage": False, **kw}
    return _location(engine, name, **values)


def _registrations(body: dict[str, Any]) -> list[str]:
    return [item["registration"] for item in body["items"]]


# --- access


@pytest.mark.parametrize("path", ENDPOINTS)
def test_lists_require_a_session(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("path", ENDPOINTS)
def test_every_role_can_read(
    client: TestClient, add_user: Callable[..., User], role: Role, path: str
) -> None:
    _sign_in(client, add_user, role)
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_load_units_have_no_create_yet(client: TestClient, add_user: Callable[..., User]) -> None:
    # Trucks and terminals are edited in test_register_editing_api.py; the load unit form
    # comes in its own PR.
    _sign_in(client, add_user, Role.ADMIN)
    assert client.post("/load-units", json={}).status_code == 405


# --- trucks


def test_trucks_list_with_carrier_and_home(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine, "Demo Kuljetus Oy")
    own = _own_carrier(test_engine)
    home = _location(test_engine, "Demo Depot")
    _truck(test_engine, carrier, registration="DEMO-B", home_location_id=home)
    _truck(
        test_engine,
        own,
        registration="DEMO-A",
        type="rigid_truck",
        drawbar_hitch=True,
        length_m="9.50",
    )
    _sign_in(client, add_user)

    body = client.get("/trucks").json()

    assert body["total"] == 2
    first, second = body["items"]
    # Sorted by registration; the own carrier is named after the own company (D73).
    assert first["registration"] == "DEMO-A"
    assert first["carrier_name"] == "Demo Own Oy"
    assert first["type"] == "rigid_truck" and first["drawbar_hitch"] is True
    assert first["length_m"] == "9.50"  # Decimal as a string, no float rounding
    assert first["home_location_name"] is None
    assert second["carrier_name"] == "Demo Kuljetus Oy"
    assert second["home_location_name"] == "Demo Depot"


def test_trucks_filters_and_archived(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    a = _carrier(test_engine, "Demo A Oy")
    b = _carrier(test_engine, "Demo B Oy")
    _truck(test_engine, a, registration="DEMO-TR-1")
    _truck(test_engine, b, registration="DEMO-RG-2", type="rigid_truck")
    archived = _truck(test_engine, a, registration="DEMO-TR-3")
    _archive(test_engine, "trucks", archived)
    _sign_in(client, add_user)

    assert _registrations(client.get("/trucks").json()) == ["DEMO-RG-2", "DEMO-TR-1"]
    assert _registrations(client.get("/trucks?include_archived=true").json()) == [
        "DEMO-RG-2",
        "DEMO-TR-1",
        "DEMO-TR-3",
    ]
    archived_item = client.get("/trucks?include_archived=true&search=TR-3").json()["items"][0]
    assert archived_item["archived_at"] is not None
    assert _registrations(client.get("/trucks?type=tractor").json()) == ["DEMO-TR-1"]
    assert _registrations(client.get(f"/trucks?carrier_id={b}").json()) == ["DEMO-RG-2"]
    assert _registrations(client.get("/trucks?search=rg").json()) == ["DEMO-RG-2"]


def test_search_matches_wildcards_literally(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    _truck(test_engine, carrier, registration="DEMO_1")
    _truck(test_engine, carrier, registration="DEMOX1")
    _sign_in(client, add_user)

    assert _registrations(client.get("/trucks?search=_").json()) == ["DEMO_1"]
    assert client.get("/trucks?search=%25").json()["total"] == 0


def test_paging(client: TestClient, add_user: Callable[..., User], test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    for n in range(5):
        _truck(test_engine, carrier, registration=f"DEMO-{n}")
    _sign_in(client, add_user)

    body = client.get("/trucks?limit=2&offset=2").json()

    assert body["total"] == 5 and body["limit"] == 2 and body["offset"] == 2
    assert _registrations(body) == ["DEMO-2", "DEMO-3"]


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=201",
        "offset=-1",
        "offset=100001",
        "type=bus",
        "carrier_id=nope",
        "search=" + "x" * 101,
    ],
)
def test_invalid_parameters_are_rejected(
    client: TestClient, add_user: Callable[..., User], query: str
) -> None:
    _sign_in(client, add_user)
    assert client.get(f"/trucks?{query}").status_code == 422


# --- load units


def test_load_units_list_fixed_body_and_filters(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine, "Demo Trans Oy")
    rigid = _truck(test_engine, carrier, registration="DEMO-RIG", type="rigid_truck")
    _body(test_engine, carrier, rigid, registration="DEMO-BODY")
    _trailer(test_engine, carrier, registration="DEMO-CURT", ldm="13.60", pallet_places=33)
    _trailer(test_engine, carrier, registration="DEMO-MEGA", body_type="mega")
    archived = _trailer(test_engine, carrier, registration="DEMO-OLD")
    _archive(test_engine, "load_units", archived)
    _sign_in(client, add_user)

    body = client.get("/load-units").json()
    assert _registrations(body) == ["DEMO-BODY", "DEMO-CURT", "DEMO-MEGA"]
    fixed, curtain, _ = body["items"]
    assert fixed["type"] == "fixed_body" and fixed["truck_registration"] == "DEMO-RIG"
    assert curtain["truck_registration"] is None
    assert curtain["ldm"] == "13.60" and curtain["pallet_places"] == 33
    assert curtain["carrier_name"] == "Demo Trans Oy" and curtain["ownership"] == "own"

    assert _registrations(client.get("/load-units?type=trailer").json()) == [
        "DEMO-CURT",
        "DEMO-MEGA",
    ]
    assert _registrations(client.get("/load-units?body_type=mega").json()) == ["DEMO-MEGA"]
    # A fixed body is found by its truck's registration as well.
    assert _registrations(client.get("/load-units?search=rig").json()) == ["DEMO-BODY"]
    assert client.get("/load-units?include_archived=true").json()["total"] == 4


# --- terminals


def test_terminals_only_terminals_with_search_and_country(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _terminal(
        test_engine,
        "Demo Terminal Vantaa",
        city="Vantaa",
        cold_storage=True,
        temperature_min="2.0",
        temperature_max="6.0",
        latitude="60.300000",
        longitude="24.950000",
    )
    _terminal(test_engine, "Demo Terminal Lübeck", country="DE", timezone="Europe/Berlin")
    archived = _terminal(test_engine, "Demo Terminal Old")
    _archive(test_engine, "locations", archived)
    _location(test_engine, "Demo Depot")  # not a terminal
    _sign_in(client, add_user)

    body = client.get("/terminals").json()
    assert [t["name"] for t in body["items"]] == ["Demo Terminal Lübeck", "Demo Terminal Vantaa"]
    lubeck, vantaa = body["items"]
    assert lubeck["has_coordinates"] is False
    assert vantaa["has_coordinates"] is True
    assert vantaa["cold_storage"] is True and vantaa["temperature_min"] == "2.0"

    by_city = client.get("/terminals?search=vantaa").json()["items"]
    assert [t["name"] for t in by_city] == ["Demo Terminal Vantaa"]
    by_country = client.get("/terminals?country=DE").json()["items"]
    assert [t["name"] for t in by_country] == ["Demo Terminal Lübeck"]
    assert client.get("/terminals?include_archived=true").json()["total"] == 3
    assert client.get("/terminals?country=de").status_code == 422
