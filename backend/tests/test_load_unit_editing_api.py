"""Load unit editing (register part 2a): trailers, fixed bodies, reefer structure, securing."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from db.models import User
from domain.roles import Role
from tests.test_fleet_db import _body, _trailer, _truck
from tests.test_register_editing_api import _set_archived, _sign_in
from tests.test_registers_db import _carrier

pytestmark = pytest.mark.usefixtures("clean_registers")


def _trailer_body(carrier: uuid.UUID, **kw: Any) -> dict[str, Any]:
    return {
        "type": "trailer",
        "carrier_id": str(carrier),
        "registration": " demo-trl-9 ",
        "body_type": "curtainsider",
        "coupling_type": "semi_trailer",
        "model_code": "CS",
        "internal_length_m": "13.40",
        "internal_width_m": "2.48",
        "internal_height_m": "2.75",
        "external_length_m": "13.60",
        "kingpin_from_front_m": "1.20",
        "kerb_weight_kg": 6800,
        "max_gross_weight_kg": 39000,
        "axles": 3,
        "ldm": "13.60",
        "pallet_places": 33,
        **kw,
    }


def _fd_body(carrier: uuid.UUID, **kw: Any) -> dict[str, Any]:
    fd: dict[str, Any] = {
        "registration": "DEMO-FD-9",
        "body_type": "reefer",
        "model_code": "FD",
        "internal_height_m": "2.60",
        "reefer": {
            "unit_name": "Demo Chill Duo 300",
            "power_source": "hybrid",
            "compartments": [
                {"temperature_min": "-25.0", "temperature_max": "-18.0"},
                {"temperature_min": "2.0", "temperature_max": "8.0"},
            ],
        },
    }
    return _trailer_body(carrier, **{**fd, **kw})


def _count(engine: Engine, table: str, unit: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE load_unit_id = :u"), {"u": unit}
            ).scalar_one()
        )


# --- access


@pytest.mark.parametrize(
    ("method", "path"), [("post", "/load-units"), ("patch", "/load-units/{id}")]
)
def test_viewer_cannot_write(
    client: TestClient, add_user: Callable[..., User], method: str, path: str
) -> None:
    _sign_in(client, add_user, Role.VIEWER)
    assert client.request(method, path.format(id=uuid.uuid4()), json={}).status_code == 403


def test_options_list_body_hosts(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    free = _truck(test_engine, carrier, registration="DEMO-R-1", type="rigid_truck")
    taken = _truck(test_engine, carrier, registration="DEMO-R-2", type="rigid_truck")
    _body(test_engine, carrier, taken)
    _truck(test_engine, carrier, registration="DEMO-T-1")  # a tractor is no host
    _sign_in(client, add_user, Role.VIEWER)

    hosts = client.get("/register-options").json()["body_hosts"]

    assert [(h["id"], h["name"], h["has_body"]) for h in hosts] == [
        (str(free), "DEMO-R-1", False),
        (str(taken), "DEMO-R-2", True),
    ]


# --- trailers


def test_create_trailer_with_securing_equipment(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine, "Demo Kuljetus Oy")
    _sign_in(client, add_user)

    securing = {
        "xl_certified": True,
        "lashing_point_count": 24,
        "lashing_point_capacity_dan": 2000,
        "load_lock_bars": 2,
        "anti_slip_mats": True,
    }
    response = client.post("/load-units", json=_trailer_body(carrier, **securing))

    assert response.status_code == 201
    body = response.json()
    assert body["registration"] == "DEMO-TRL-9"
    assert body["carrier_name"] == "Demo Kuljetus Oy"
    assert body["reefer"] is None
    assert {k: body[k] for k in securing} == securing
    assert client.get(f"/load-units/{body['id']}").json() == body


def test_securing_is_optional(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """D108: unknown securing equipment is stored as null (Plan Check: OPEN)."""
    _sign_in(client, add_user)
    body = client.post("/load-units", json=_trailer_body(_carrier(test_engine))).json()
    for field in ("lashing_point_count", "lashing_point_capacity_dan", "load_lock_bars"):
        assert body[field] is None
    assert body["anti_slip_mats"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"tail_lift_capacity_kg": 1000},  # D111: needs a tail lift
        {"lashing_strap_capacity_dan": 0},
        {"lashing_strap_stf_dan": 0},
        {"coupling_type": None},
        {"kingpin_from_front_m": "14.00"},  # beyond the outer length
        {"model_code": "MEGA"},  # needs a mega body
        {"model_code": "FB"},  # thermo code needs a reefer body
        {"ownership": "leased"},  # needs the lease start
        {"lease_valid_from": "2026-01-01"},  # own unit has no lease
        {"lashing_point_capacity_dan": 0},
        {"load_lock_bars": -1},
        {"partition_max_rear_share": "0.333"},  # FD only
        {"door_height_m": "2.80"},  # higher than the space
        {"external_width_m": "2.40"},  # narrower than the inside
        {"truck_id": str(uuid.uuid4())},  # a trailer has no truck
        {"reefer": {"unit_name": "X", "power_source": "diesel", "compartments": []}},
    ],
)
def test_create_trailer_rejects_broken_rows(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, change: dict[str, Any]
) -> None:
    _sign_in(client, add_user)
    response = client.post("/load-units", json=_trailer_body(_carrier(test_engine), **change))
    assert response.status_code == 422


def test_duplicate_registration_is_409(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    _trailer(test_engine, carrier, registration="DEMO-TRL-9")
    _sign_in(client, add_user)

    response = client.post("/load-units", json=_trailer_body(carrier))

    assert response.status_code == 409 and response.json()["detail"] == "registration_taken"


# --- thermo structure (D76)


def test_create_fd_builds_its_reefer_structure(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)
    response = client.post("/load-units", json=_fd_body(_carrier(test_engine)))

    assert response.status_code == 201
    unit = response.json()["id"]
    assert _count(test_engine, "reefer_units", unit) == 1
    assert _count(test_engine, "reefer_evaporators", unit) == 2
    assert _count(test_engine, "compartments", unit) == 2
    with test_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.number, e.position, l.partition FROM compartments c"
                " JOIN reefer_evaporators e ON e.id = c.evaporator_id"
                " JOIN load_units l ON l.id = c.load_unit_id"
                " WHERE c.load_unit_id = :u ORDER BY c.number"
            ),
            {"u": unit},
        ).all()
    assert [tuple(r) for r in rows] == [(1, "front", True), (2, "rear", True)]
    reefer = response.json()["reefer"]
    assert reefer["compartments"][1]["temperature_max"] == "8.0"


@pytest.mark.parametrize(
    "change",
    [
        {"reefer": None},  # FD needs its machine
        {"model_code": "FB"},  # FB has one compartment, two given
        {"model_code": "FS"},  # FS needs side doors (and one compartment)
        {"pallet_places": None},  # FD needs its pallet places for the partition
        {"pallet_places": 33, "min_pallets_rear": 30},  # no partition position fits
    ],
)
def test_create_thermo_rejects_a_wrong_structure(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, change: dict[str, Any]
) -> None:
    _sign_in(client, add_user)
    response = client.post("/load-units", json=_fd_body(_carrier(test_engine), **change))
    assert response.status_code == 422


def test_edit_fd_keeps_its_structure(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)
    unit = client.post("/load-units", json=_fd_body(_carrier(test_engine))).json()
    path = f"/load-units/{unit['id']}"

    reefer = {**unit["reefer"], "unit_name": "Demo Chill Duo 400"}
    reefer["compartments"][1] = {"temperature_min": "-5.0", "temperature_max": "12.0"}
    edited = client.patch(path, json={"reefer": reefer, "partition_max_rear_share": "0.333"})
    assert edited.status_code == 200
    assert edited.json()["reefer"]["unit_name"] == "Demo Chill Duo 400"
    assert edited.json()["reefer"]["compartments"][1]["temperature_min"] == "-5.0"
    assert _count(test_engine, "compartments", unit["id"]) == 2

    # The structure follows the model: no switch between thermo models or to a dry body.
    for change in ({"model_code": "FB"}, {"body_type": "box", "model_code": None, "reefer": None}):
        response = client.patch(path, json=change)
        assert response.status_code in (409, 422)
    assert (
        client.patch(
            path,
            json={
                "model_code": "FB",
                "partition_max_rear_share": None,
                "reefer": {
                    **reefer,
                    "compartments": [
                        {**reefer["compartments"][0], "independently_controlled": False}
                    ],
                },
            },
        ).json()["detail"]
        == "thermo_structure"
    )


def test_a_reefer_body_without_machine_gets_one_on_edit(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """D76 (3.12.2026): every reefer body has a machine; an old row without one gets it on edit."""
    carrier = _carrier(test_engine)
    truck = _truck(test_engine, carrier, type="rigid_truck", length_m="9.50")
    body_id = _body(test_engine, carrier, truck, body_type="reefer")
    _sign_in(client, add_user)
    path = f"/load-units/{body_id}"

    assert client.get(path).json()["reefer"] is None
    assert client.patch(path, json={"ldm": "6.00"}).status_code == 422  # machine missing
    reefer = {
        "unit_name": "Demo Chill Mono 100",
        "power_source": "electric",
        "plug_in_capable": True,
        "compartments": [{"temperature_min": "-25.0", "temperature_max": "8.0"}],
    }
    edited = client.patch(path, json={"reefer": reefer})
    assert edited.status_code == 200
    assert edited.json()["reefer"]["plug_in_capable"] is True
    assert _count(test_engine, "reefer_units", str(body_id)) == 1
    assert _count(test_engine, "reefer_evaporators", str(body_id)) == 1


def test_fd_zones_are_always_controlled_separately(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """D76: front -20 °C and rear +5 °C behind the partition; each zone has its own control."""
    _sign_in(client, add_user)
    unit = client.post("/load-units", json=_fd_body(_carrier(test_engine))).json()
    flags = [c["independently_controlled"] for c in unit["reefer"]["compartments"]]
    assert flags == [True, True]


def test_new_reefer_body_needs_its_machine(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)
    body = _trailer_body(_carrier(test_engine), body_type="reefer", model_code=None)
    assert client.post("/load-units", json=body).status_code == 422


# --- fixed bodies (D39)


def test_create_fixed_body_on_a_rigid_truck(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    other = _carrier(test_engine, "Demo Other Oy")
    rigid = _truck(test_engine, carrier, registration="DEMO-R-1", type="rigid_truck")
    tractor = _truck(test_engine, carrier, registration="DEMO-T-1")
    _sign_in(client, add_user)

    fixed = {
        "type": "fixed_body",
        "truck_id": str(rigid),
        "carrier_id": str(carrier),
        "registration": "DEMO-BOD-9",
        "body_type": "box",
        "internal_length_m": "6.20",
        "internal_width_m": "2.45",
        "internal_height_m": "2.40",
        "tail_lift": True,
    }
    created = client.post("/load-units", json=fixed)
    assert created.status_code == 201
    assert created.json()["truck_registration"] == "DEMO-R-1"

    # One body per truck; the host is a rigid truck of the same carrier.
    again = client.post("/load-units", json={**fixed, "registration": "DEMO-BOD-10"})
    assert again.status_code == 409 and again.json()["detail"] == "truck_has_body"
    on_tractor = client.post(
        "/load-units", json={**fixed, "registration": "DEMO-BOD-11", "truck_id": str(tractor)}
    )
    assert on_tractor.json()["detail"] == "fixed_body_host"
    wrong_carrier = client.patch(
        f"/load-units/{created.json()['id']}", json={"carrier_id": str(other)}
    )
    assert wrong_carrier.json()["detail"] == "fixed_body_host"
    # Vehicle fields live on the truck.
    with_axles = client.post(
        "/load-units", json={**fixed, "registration": "DEMO-BOD-12", "axles": 2}
    )
    assert with_axles.status_code == 422


def test_fixed_body_needs_an_active_truck(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    rigid = _truck(test_engine, carrier, type="rigid_truck")
    _set_archived(test_engine, "trucks", rigid)
    _sign_in(client, add_user)

    response = client.post(
        "/load-units",
        json={
            "type": "fixed_body",
            "truck_id": str(rigid),
            "carrier_id": str(carrier),
            "registration": "DEMO-BOD-9",
            "body_type": "box",
            "internal_length_m": "6.20",
            "internal_width_m": "2.45",
            "internal_height_m": "2.40",
        },
    )
    assert response.status_code == 422 and response.json()["detail"] == "truck_inactive"


# --- editing


def test_patch_merges_and_keeps_the_type(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    unit = _trailer(test_engine, carrier, registration="DEMO-TRL-1")
    _sign_in(client, add_user)
    path = f"/load-units/{unit}"

    edited = client.patch(path, json={"lashing_point_count": 20, "side_doors": True})
    assert edited.status_code == 200
    assert edited.json()["lashing_point_count"] == 20 and edited.json()["internal_length_m"]
    assert client.patch(path, json={"type": "fixed_body"}).status_code == 422  # not editable
    assert client.patch(path, json={"registration": None}).status_code == 422
    # D113: a semi-trailer may have a tail lift, with its capacity (D111).
    lift = client.patch(path, json={"tail_lift": True, "tail_lift_capacity_kg": 1500})
    assert lift.status_code == 200 and lift.json()["tail_lift_capacity_kg"] == 1500


def test_archived_load_unit_is_restored_before_editing(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    unit = _trailer(test_engine, _carrier(test_engine))
    _set_archived(test_engine, "load_units", unit)
    _sign_in(client, add_user)

    response = client.patch(f"/load-units/{unit}", json={"axles": 2})
    assert response.status_code == 409 and response.json()["detail"] == "row_archived"


def test_edit_a_reefer_body_without_code_that_has_a_machine(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """Like the seeded reefer fixed body: no thermo code, one machine and one or two zones."""
    from tests.test_fleet_db import _compartment, _evaporator, _reefer

    carrier = _carrier(test_engine)
    unit = _trailer(test_engine, carrier, body_type="reefer", model_code=None)
    machine = _reefer(test_engine, unit)
    front = _evaporator(test_engine, machine, unit, "front")
    rear = _evaporator(test_engine, machine, unit, "rear")
    _compartment(test_engine, unit, 1, evaporator_id=front)
    _compartment(test_engine, unit, 2, evaporator_id=rear)
    _sign_in(client, add_user)
    path = f"/load-units/{unit}"

    assert len(client.get(path).json()["reefer"]["compartments"]) == 2
    edited = client.patch(path, json={"lashing_point_count": 18})
    assert edited.status_code == 200
    # D76: a reefer body keeps its machine; reefer: null is refused.
    assert client.patch(path, json={"reefer": None}).status_code == 422
    assert _count(test_engine, "reefer_units", str(unit)) == 1


def test_moving_a_fixed_body_to_a_truck_with_a_body_is_409(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    first = _truck(test_engine, carrier, registration="DEMO-R-1", type="rigid_truck")
    second = _truck(test_engine, carrier, registration="DEMO-R-2", type="rigid_truck")
    body = _body(test_engine, carrier, first)
    _body(test_engine, carrier, second)
    _sign_in(client, add_user)

    response = client.patch(f"/load-units/{body}", json={"truck_id": str(second)})
    assert response.status_code == 409 and response.json()["detail"] == "truck_has_body"


def test_duplicate_registration_on_a_thermo_edit_is_409(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    carrier = _carrier(test_engine)
    _trailer(test_engine, carrier, registration="DEMO-TAKEN")
    _sign_in(client, add_user)
    unit = client.post("/load-units", json=_fd_body(carrier)).json()

    response = client.patch(f"/load-units/{unit['id']}", json={"registration": "DEMO-TAKEN"})
    assert response.status_code == 409 and response.json()["detail"] == "registration_taken"


@pytest.mark.parametrize("char", ["\u202e", "\u200b", "\u2028", "\u0085"])
def test_invisible_and_bidi_characters_are_refused(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, char: str
) -> None:
    _sign_in(client, add_user)
    body = _trailer_body(_carrier(test_engine), registration=f"DEMO{char}1")
    assert client.post("/load-units", json=body).status_code == 422


def test_new_reefer_structure_follows_the_model(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """A reefer body without a code gets one zone; two are refused with 422, not a crash."""
    _sign_in(client, add_user)
    fd = _fd_body(_carrier(test_engine))
    body = {**fd, "model_code": None, "partition_max_rear_share": None}
    assert client.post("/load-units", json=body).status_code == 422


def test_electric_unit_cannot_be_unpluggable(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    _sign_in(client, add_user)
    fd = _fd_body(_carrier(test_engine))
    fd["reefer"] = {**fd["reefer"], "power_source": "electric", "plug_in_capable": False}
    assert client.post("/load-units", json=fd).status_code == 422


def test_removing_the_tail_lift_clears_its_capacity(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    unit = _trailer(test_engine, _carrier(test_engine), tail_lift=True, tail_lift_capacity_kg=1500)
    _sign_in(client, add_user)
    response = client.patch(f"/load-units/{unit}", json={"tail_lift": False})
    assert response.status_code == 200 and response.json()["tail_lift_capacity_kg"] is None


def test_strap_stf_is_recorded(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    """D108: STF sizes top-over lashing, LC direct lashing; both optional."""
    _sign_in(client, add_user)
    straps = {
        "lashing_strap_count": 20,
        "lashing_strap_capacity_dan": 2500,
        "lashing_strap_stf_dan": 400,
    }
    body = client.post("/load-units", json=_trailer_body(_carrier(test_engine), **straps)).json()
    assert {k: body[k] for k in straps} == straps
