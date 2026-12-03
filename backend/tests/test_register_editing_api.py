"""Register editing: trucks and terminals (add, edit), archive and restore for all three."""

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
from tests.test_registers_db import _carrier, _insert, _location, _own_carrier

pytestmark = pytest.mark.usefixtures("clean_registers")


def _sign_in(client: TestClient, add_user: Callable[..., User], role: Role = Role.PLANNER) -> None:
    user = add_user(email=f"{role.value}@demo.example.com", role=role)
    response = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 204


def _archived_at(engine: Engine, table: str, row_id: uuid.UUID | str) -> Any:
    with engine.connect() as conn:
        return conn.execute(
            text(f"SELECT archived_at FROM {table} WHERE id = :id"), {"id": row_id}
        ).scalar_one()


def _set_archived(engine: Engine, table: str, row_id: uuid.UUID) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE {table} SET archived_at = now() WHERE id = :id"), {"id": row_id})


def _truck_body(carrier: uuid.UUID, **kw: Any) -> dict[str, Any]:
    return {
        "registration": " demo-tr-1 ",
        "type": "tractor",
        "carrier_id": str(carrier),
        "length_m": "6.20",
        "kerb_weight_kg": 7800,
        "max_gross_weight_kg": 26000,
        "axles": 3,
        **kw,
    }


def _terminal_body(**kw: Any) -> dict[str, Any]:
    return {
        "name": "Demo Terminal Kuopio",
        "postal_code": "70100",
        "city": "Kuopio",
        "country": "FI",
        "timezone": "Europe/Helsinki",
        "loading_docks": 6,
        "cold_storage": True,
        "temperature_min": "-25.0",
        "temperature_max": "8.0",
        **kw,
    }


def _terminal(engine: Engine, name: str = "Demo Terminal", **kw: Any) -> uuid.UUID:
    return _location(
        engine, name, **{"type": "terminal", "loading_docks": 4, "cold_storage": False, **kw}
    )


# --- access

WRITES = (
    ("post", "/trucks"),
    ("patch", "/trucks/{id}"),
    ("post", "/trucks/{id}/archive"),
    ("post", "/trucks/{id}/unarchive"),
    ("post", "/load-units/{id}/archive"),
    ("post", "/load-units/{id}/unarchive"),
    ("post", "/terminals"),
    ("patch", "/terminals/{id}"),
    ("post", "/terminals/{id}/archive"),
    ("post", "/terminals/{id}/unarchive"),
)


@pytest.mark.parametrize(("method", "path"), WRITES)
def test_writes_need_a_session(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path.format(id=uuid.uuid4()), json={})
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path"), WRITES)
def test_viewer_cannot_write(
    client: TestClient, add_user: Callable[..., User], method: str, path: str
) -> None:
    _sign_in(client, add_user, Role.VIEWER)
    response = client.request(method, path.format(id=uuid.uuid4()), json={})
    assert response.status_code == 403


def test_writes_need_the_csrf_header(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)
    truck = _truck(test_engine, _carrier(test_engine))
    client.headers.pop("X-Requested-With")
    assert client.post(f"/trucks/{truck}/archive").status_code == 403
    assert _archived_at(test_engine, "trucks", truck) is None


def test_options_list_active_carriers_and_homes(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _carrier(test_engine, "Demo Kuljetus Oy")
    _own_carrier(test_engine)
    gone = _carrier(test_engine, "Demo Old Oy")
    _set_archived(test_engine, "carriers", gone)
    _terminal(test_engine, "Demo Terminal")
    _location(test_engine, "Demo Depot")
    _location(test_engine, "Demo Port", type="port")
    _sign_in(client, add_user, Role.VIEWER)

    body = client.get("/register-options").json()

    assert [c["name"] for c in body["carriers"]] == ["Demo Kuljetus Oy", "Demo Own Oy"]
    # A truck's home base is one of our terminals (Toni 3.12.2026).
    assert [h["name"] for h in body["home_locations"]] == ["Demo Terminal"]


# --- trucks


@pytest.mark.parametrize("role", [Role.ADMIN, Role.PLANNER])
def test_create_truck(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, role: Role
) -> None:
    carrier = _carrier(test_engine, "Demo Kuljetus Oy")
    home = _terminal(test_engine)
    _sign_in(client, add_user, role)

    response = client.post(
        "/trucks",
        json=_truck_body(carrier, home_location_id=str(home), fifth_wheel_from_front_m="3.60"),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["registration"] == "DEMO-TR-1"  # trimmed and upper case
    assert body["carrier_name"] == "Demo Kuljetus Oy"
    assert body["home_location_name"] == "Demo Terminal"
    assert body["length_m"] == "6.20"
    assert body["archived_at"] is None
    assert client.get(f"/trucks/{body['id']}").json() == body


@pytest.mark.parametrize(
    "change",
    [
        {"fifth_wheel_from_front_m": "6.30"},  # beyond the length
        {"max_combination_weight_kg": 20000},  # below gross weight
        {"max_gross_weight_kg": 5000},  # below kerb weight
        {"length_m": "6.205"},  # precision
        {"registration": "   "},
        {"unknown": 1},
    ],
)
def test_create_truck_rejects_broken_rows(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, change: dict[str, Any]
) -> None:
    carrier = _carrier(test_engine)
    _sign_in(client, add_user)
    assert client.post("/trucks", json=_truck_body(carrier, **change)).status_code == 422


def test_create_truck_rejects_archived_links(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    archived_carrier = _carrier(test_engine, "Demo Old Oy")
    _set_archived(test_engine, "carriers", archived_carrier)
    port = _location(test_engine, "Demo Port", type="port")
    _sign_in(client, add_user)

    assert client.post("/trucks", json=_truck_body(archived_carrier)).status_code == 422
    assert client.post("/trucks", json=_truck_body(uuid.uuid4())).status_code == 422
    response = client.post("/trucks", json=_truck_body(carrier, home_location_id=str(port)))
    assert response.status_code == 422
    # A depot is not a home base either: homes are our terminals (Toni 3.12.2026).
    depot = _location(test_engine, "Demo Depot")
    response = client.post("/trucks", json=_truck_body(carrier, home_location_id=str(depot)))
    assert response.status_code == 422


def test_duplicate_registration_is_409(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    _truck(test_engine, carrier, registration="DEMO-TR-1")
    _sign_in(client, add_user)

    response = client.post("/trucks", json=_truck_body(carrier))

    assert response.status_code == 409
    assert response.json()["detail"] == "registration_taken"


def test_patch_truck_merges_and_validates_the_whole_row(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    truck = _truck(test_engine, carrier, registration="DEMO-TR-1", low_fifth_wheel=True)
    _sign_in(client, add_user)

    ok = client.patch(f"/trucks/{truck}", json={"axles": 2, "max_combination_weight_kg": 44000})
    assert ok.status_code == 200
    assert ok.json()["axles"] == 2 and ok.json()["low_fifth_wheel"] is True

    # A shorter truck cannot keep a fifth wheel beyond its length (the merged row is checked).
    assert (
        client.patch(f"/trucks/{truck}", json={"fifth_wheel_from_front_m": "3.70"}).status_code
        == 200
    )
    assert client.patch(f"/trucks/{truck}", json={"length_m": "3.50"}).status_code == 422
    # D104: special trucks, e.g. a rigid truck that keeps its low fifth wheel and gets a hitch.
    special = {"type": "rigid_truck", "drawbar_hitch": True}
    assert client.patch(f"/trucks/{truck}", json=special).status_code == 200
    # Required fields cannot be cleared; optional ones can.
    assert client.patch(f"/trucks/{truck}", json={"axles": None}).status_code == 422
    cleared = client.patch(f"/trucks/{truck}", json={"max_combination_weight_kg": None})
    assert cleared.json()["max_combination_weight_kg"] is None


def test_patch_truck_keeps_its_fixed_body_valid(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    other = _carrier(test_engine, "Demo Other Oy")
    truck = _truck(test_engine, carrier, type="rigid_truck", length_m="9.50")
    _body(test_engine, carrier, truck, registration="DEMO-BOD-1")
    _sign_in(client, add_user)

    assert client.get(f"/trucks/{truck}").json()["fixed_body_registration"] == "DEMO-BOD-1"
    assert client.patch(f"/trucks/{truck}", json={"type": "tractor"}).status_code == 422
    assert client.patch(f"/trucks/{truck}", json={"carrier_id": str(other)}).status_code == 422


def test_patch_truck_keeps_an_archived_home_it_already_has(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    home = _terminal(test_engine)
    truck = _truck(test_engine, _carrier(test_engine), home_location_id=home)
    _set_archived(test_engine, "locations", home)
    _sign_in(client, add_user)

    # History stays: an unrelated edit does not force a new home (D72).
    assert client.patch(f"/trucks/{truck}", json={"axles": 2}).status_code == 200


def test_missing_rows_are_404(client: TestClient, add_user: Callable[..., User]) -> None:
    _sign_in(client, add_user)
    missing = uuid.uuid4()
    assert client.get(f"/trucks/{missing}").status_code == 404
    assert client.patch(f"/trucks/{missing}", json={}).status_code == 404
    assert client.get(f"/terminals/{missing}").status_code == 404
    assert client.post(f"/load-units/{missing}/archive").status_code == 404


# --- archiving


def test_archive_and_restore_truck(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    truck = _truck(test_engine, _carrier(test_engine))
    _sign_in(client, add_user)

    first = client.post(f"/trucks/{truck}/archive").json()["archived_at"]
    assert first is not None
    # Archiving twice keeps the first time.
    assert client.post(f"/trucks/{truck}/archive").json()["archived_at"] == first
    assert client.get("/trucks").json()["total"] == 0

    assert client.post(f"/trucks/{truck}/unarchive").json()["archived_at"] is None
    assert _archived_at(test_engine, "trucks", truck) is None


def test_truck_with_an_active_fixed_body_is_not_archived(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    truck = _truck(test_engine, carrier, type="rigid_truck", length_m="9.50")
    body = _body(test_engine, carrier, truck)
    _sign_in(client, add_user)

    response = client.post(f"/trucks/{truck}/archive")
    assert response.status_code == 409 and response.json()["detail"] == "fixed_body_active"

    assert client.post(f"/load-units/{body}/archive").status_code == 200
    assert client.post(f"/trucks/{truck}/archive").status_code == 200
    # The body comes back only after its truck.
    blocked = client.post(f"/load-units/{body}/unarchive")
    assert blocked.status_code == 409 and blocked.json()["detail"] == "truck_archived"
    assert client.post(f"/trucks/{truck}/unarchive").status_code == 200
    assert client.post(f"/load-units/{body}/unarchive").status_code == 200


def test_archive_and_restore_trailer(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    trailer = _trailer(test_engine, _carrier(test_engine))
    _sign_in(client, add_user, Role.ADMIN)

    assert client.post(f"/load-units/{trailer}/archive").status_code == 200
    assert _archived_at(test_engine, "load_units", trailer) is not None
    assert client.post(f"/load-units/{trailer}/unarchive").status_code == 200
    assert _archived_at(test_engine, "load_units", trailer) is None


# --- terminals


def test_create_and_edit_terminal(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)

    created = client.post("/terminals", json=_terminal_body(address="  "))
    assert created.status_code == 201
    body = created.json()
    assert body["temperature_min"] == "-25.0"
    assert body["address"] is None  # blank text is stored as missing

    terminal = body["id"]
    # Turning cold storage off while a range is set is refused; clearing both works.
    assert client.patch(f"/terminals/{terminal}", json={"cold_storage": False}).status_code == 422
    clear = {"cold_storage": False, "temperature_min": None, "temperature_max": None}
    edited = client.patch(f"/terminals/{terminal}", json=clear)
    assert edited.status_code == 200
    assert edited.json()["temperature_max"] is None

    listed = client.get("/terminals").json()["items"]
    assert [t["name"] for t in listed] == ["Demo Terminal Kuopio"]

    # D106: forklift and mobile ramp, null = not known.
    assert body["forklift_available"] is None and body["mobile_ramp_available"] is None
    handling = {"forklift_available": True, "mobile_ramp_available": False}
    saved = client.patch(f"/terminals/{terminal}", json=handling).json()
    assert saved["forklift_available"] is True and saved["mobile_ramp_available"] is False
    unknown = client.patch(f"/terminals/{terminal}", json={"forklift_available": None}).json()
    assert unknown["forklift_available"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"loading_docks": -1},
        {"postal_code": "7010"},  # Finnish codes are five digits
        {"timezone": "Europe/Nowhere"},
        {"latitude": "62.89"},  # without longitude
        {"temperature_min": "9.0"},  # above max
        {"country": "fi"},
        {"name": " "},
    ],
)
def test_create_terminal_rejects_broken_rows(
    client: TestClient, add_user: Callable[..., User], change: dict[str, Any]
) -> None:
    _sign_in(client, add_user)
    assert client.post("/terminals", json=_terminal_body(**change)).status_code == 422


def test_terminal_name_is_unique_across_places(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _location(test_engine, "Demo Terminal Kuopio")  # a depot with the same name
    _sign_in(client, add_user)

    response = client.post("/terminals", json=_terminal_body())

    assert response.status_code == 409 and response.json()["detail"] == "name_taken"


def test_terminal_routes_do_not_touch_other_places(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    depot = _location(test_engine, "Demo Depot")
    _sign_in(client, add_user, Role.ADMIN)

    assert client.patch(f"/terminals/{depot}", json={"name": "X"}).status_code == 404
    assert client.post(f"/terminals/{depot}/archive").status_code == 404


def test_only_admins_archive_terminals(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    terminal = _terminal(test_engine)
    _sign_in(client, add_user)  # planner

    assert client.post(f"/terminals/{terminal}/archive").status_code == 403
    assert client.post(f"/terminals/{terminal}/unarchive").status_code == 403
    # Planners still edit terminals.
    assert client.patch(f"/terminals/{terminal}", json={"loading_docks": 5}).status_code == 200


def test_archive_and_restore_terminal(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    terminal = _terminal(test_engine)
    _sign_in(client, add_user, Role.ADMIN)

    assert client.post(f"/terminals/{terminal}/archive").status_code == 200
    assert client.get("/terminals").json()["total"] == 0
    assert client.post(f"/terminals/{terminal}/unarchive").status_code == 200
    assert client.get("/terminals").json()["total"] == 1


# --- hardening (review findings)


@pytest.mark.parametrize(
    ("path", "field"),
    [("/trucks", "registration"), ("/terminals", "name"), ("/terminals", "city")],
)
def test_control_characters_are_refused(
    client: TestClient,
    add_user: Callable[..., User],
    test_engine: Engine,
    path: str,
    field: str,
) -> None:
    carrier = _carrier(test_engine)
    _sign_in(client, add_user)
    body = _truck_body(carrier) if path == "/trucks" else _terminal_body()
    body[field] = "DEMO\u0000X"
    assert client.post(path, json=body).status_code == 422


def test_archived_rows_are_restored_before_editing(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    truck = _truck(test_engine, _carrier(test_engine))
    terminal = _terminal(test_engine)
    _set_archived(test_engine, "trucks", truck)
    _set_archived(test_engine, "locations", terminal)
    _sign_in(client, add_user)

    for path in (f"/trucks/{truck}", f"/terminals/{terminal}"):
        response = client.patch(path, json={})
        assert response.status_code == 409 and response.json()["detail"] == "row_archived"


def test_writes_are_logged_with_user_and_row(
    client: TestClient,
    add_user: Callable[..., User],
    test_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    truck = _truck(test_engine, _carrier(test_engine))
    _sign_in(client, add_user)

    with caplog.at_level("INFO", logger="fleetfreight.registers"):
        client.post(f"/trucks/{truck}/archive")

    [record] = [r for r in caplog.records if r.name == "fleetfreight.registers"]
    assert f"archive: truck {truck} by user" in record.getMessage()


# --- rules that span tables (domain review)


def _linehaul(engine: Engine, origin: uuid.UUID, destination: uuid.UUID, **kw: Any) -> uuid.UUID:
    values: dict[str, Any] = {
        "origin_terminal_id": origin,
        "destination_terminal_id": destination,
        "weekdays": [1, 2, 3, 4, 5],
        "departure_time": "21:00",
        "cutoff_time": "18:00",
        "arrival_day": 1,
        "arrival_time": "03:00",
        "delivery_days": 1,
        "valid_from": "2026-01-01",
        **kw,
    }
    return _insert(engine, "ltl_linehauls", **values)


def test_cold_storage_stays_while_a_thermo_linehaul_runs(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    cold_a = _terminal(test_engine, "Demo Cold A", cold_storage=True)
    cold_b = _terminal(test_engine, "Demo Cold B", cold_storage=True)
    line = _linehaul(test_engine, cold_a, cold_b, temperature_controlled=True)
    _sign_in(client, add_user)

    response = client.patch(f"/terminals/{cold_b}", json={"cold_storage": False})
    assert response.status_code == 409 and response.json()["detail"] == "thermo_linehaul_active"

    # An ended line no longer holds the terminal.
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE ltl_linehauls SET valid_until = '2026-01-31' WHERE id = :id"), {"id": line}
        )
    assert client.patch(f"/terminals/{cold_b}", json={"cold_storage": False}).status_code == 200


def test_linehaul_terminal_keeps_country_and_is_not_archived(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    a = _terminal(test_engine, "Demo A")
    b = _terminal(test_engine, "Demo B")
    _linehaul(test_engine, a, b)
    _sign_in(client, add_user, Role.ADMIN)

    moved = client.patch(f"/terminals/{a}", json={"timezone": "Europe/Stockholm"})
    assert moved.status_code == 409 and moved.json()["detail"] == "linehaul_active"
    archived = client.post(f"/terminals/{a}/archive")
    assert archived.status_code == 409 and archived.json()["detail"] == "linehaul_active"
    # Other edits work.
    assert client.patch(f"/terminals/{a}", json={"loading_docks": 9}).status_code == 200


def test_equipment_of_an_archived_carrier_is_not_restored(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    truck = _truck(test_engine, carrier)
    trailer = _trailer(test_engine, carrier)
    for table, row in (("trucks", truck), ("load_units", trailer), ("carriers", carrier)):
        _set_archived(test_engine, table, row)
    _sign_in(client, add_user)

    for path in (f"/trucks/{truck}/unarchive", f"/load-units/{trailer}/unarchive"):
        response = client.post(path)
        assert response.status_code == 409 and response.json()["detail"] == "carrier_archived"


def test_cross_table_refusals_have_codes(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    other = _carrier(test_engine, "Demo Other Oy")
    truck = _truck(test_engine, carrier, type="rigid_truck", length_m="9.50")
    _body(test_engine, carrier, truck)
    port = _location(test_engine, "Demo Port", type="port")
    _sign_in(client, add_user)

    def detail(response: Any) -> str:
        assert response.status_code == 422
        return str(response.json()["detail"])

    assert detail(client.patch(f"/trucks/{truck}", json={"carrier_id": str(other)})) == (
        "fixed_body_host"
    )
    assert detail(client.post("/trucks", json=_truck_body(uuid.uuid4()))) == "carrier_inactive"
    body = _truck_body(carrier, home_location_id=str(port))
    assert detail(client.post("/trucks", json=body)) == "home_invalid"
