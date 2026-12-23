"""The department register and the order list's department and direction filters (D141, D148)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from db.models import User
from domain.roles import Role
from tests.test_orders_api import _confirm, _create, _example, _put, _sign_in, planner, world
from tests.test_registers_db import _insert

__all__ = ["planner", "world"]  # fixtures
pytestmark = pytest.mark.usefixtures("clean_registers")
World = dict[str, uuid.UUID]


@pytest.fixture
def admin(client: TestClient, add_user: Callable[..., User]) -> User:
    return _sign_in(client, add_user, Role.ADMIN)


def _add(client: TestClient, name: str) -> dict[str, Any]:
    response = client.post("/departments", json={"name": name})
    assert response.status_code == 201, response.text
    row: dict[str, Any] = response.json()
    return row


def _names(client: TestClient, **params: Any) -> list[str]:
    response = client.get("/departments", params=params)
    assert response.status_code == 200, response.text
    return [row["name"] for row in response.json()["items"]]


def _log(engine: Engine, department_id: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT action, field, old_value, new_value, changed_by IS NOT NULL FROM audit_log"
                " WHERE entity_type = 'department' AND entity_id = :i ORDER BY changed_at, field"
            ),
            {"i": department_id},
        )
        return [tuple(row) for row in rows]


WRITES: tuple[tuple[str, str, Any], ...] = (
    ("POST", "/departments", {"name": "Demo"}),
    ("PUT", "/departments/order", {"department_ids": []}),
    ("PATCH", "/departments/{id}", {"name": "Demo"}),
    ("POST", "/departments/{id}/archive", None),
    ("POST", "/departments/{id}/unarchive", None),
)


@pytest.mark.parametrize("role", [Role.PLANNER, Role.VIEWER])
def test_only_admins_write_and_everyone_reads(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine, role: Role
) -> None:
    row = _insert(test_engine, "departments", name="Demo Department", sort_order=1)
    _sign_in(client, add_user, role)
    for method, path, body in WRITES:
        response = client.request(method, path.format(id=row), json=body)
        assert response.status_code == 403, path
    assert _names(client) == ["Demo Department"]


def test_unknown_departments_are_404(client: TestClient, admin: User) -> None:
    for method, path, body in WRITES[2:]:
        response = client.request(method, path.format(id=uuid.uuid4()), json=body)
        assert response.status_code == 404, path


def test_add_rename_archive_and_restore_with_the_change_log(
    client: TestClient, admin: User, test_engine: Engine
) -> None:
    first, second = _add(client, "  Demo A "), _add(client, "Demo B")
    assert (first["name"], first["sort_order"], second["sort_order"]) == ("Demo A", 1, 2)
    renamed = client.patch(f"/departments/{first['id']}", json={"name": "Demo C"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Demo C"

    archived = client.post(f"/departments/{first['id']}/archive").json()["archived_at"]
    assert archived is not None
    # archiving twice keeps the first time and is logged once
    again = client.post(f"/departments/{first['id']}/archive").json()["archived_at"]
    assert again == archived
    assert _names(client) == ["Demo B"]
    assert _names(client, include_archived=True) == ["Demo B", "Demo C"]
    assert client.get("/lookups/departments").json()["items"] == [
        {"id": second["id"], "name": "Demo B"}
    ]
    refused = client.patch(f"/departments/{first['id']}", json={"name": "Demo D"})
    assert (refused.status_code, refused.json()["detail"]) == (409, "row_archived")

    # a restored department goes to the end of the list; restoring twice changes nothing
    for _ in range(2):
        assert client.post(f"/departments/{first['id']}/unarchive").status_code == 200
    assert _names(client) == ["Demo B", "Demo C"]
    log = _log(test_engine, first["id"])
    assert [(row[0], row[1]) for row in log] == [
        ("create", None),
        ("update", "name"),
        ("update", "archived_at"),
        ("update", "archived_at"),
        ("update", "sort_order"),
    ]
    assert log[1][2:] == ("Demo A", "Demo C", True)


def test_a_name_in_use_is_refused_whatever_its_letter_case(client: TestClient, admin: User) -> None:
    first, second = _add(client, "Demo A"), _add(client, "Demo B")
    taken = client.post("/departments", json={"name": "demo a"})
    assert (taken.status_code, taken.json()["detail"]) == (409, "name_taken")
    taken = client.patch(f"/departments/{second['id']}", json={"name": "DEMO A"})
    assert (taken.status_code, taken.json()["detail"]) == (409, "name_taken")
    # its own name in another case is a rename
    assert client.patch(f"/departments/{first['id']}", json={"name": "DEMO A"}).status_code == 200
    client.post(f"/departments/{first['id']}/archive")
    hidden = client.post("/departments", json={"name": "Demo A"})
    assert (hidden.status_code, hidden.json()["detail"]) == (409, "name_taken_archived")


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "Demo\u202eA", None])
def test_a_bad_name_is_422(client: TestClient, admin: User, name: str | None) -> None:
    assert client.post("/departments", json={"name": name}).status_code == 422


def test_the_order_of_the_list(client: TestClient, admin: User, test_engine: Engine) -> None:
    a, b, c = (_add(client, f"Demo {letter}")["id"] for letter in "ABC")
    client.post(f"/departments/{c}/archive")
    response = client.put("/departments/order", json={"department_ids": [b, a]})
    assert [row["name"] for row in response.json()["items"]] == ["Demo B", "Demo A"]
    assert _names(client) == ["Demo B", "Demo A"]
    # only the moved rows are logged
    assert client.put("/departments/order", json={"department_ids": [b, a]}).status_code == 200
    assert len(_log(test_engine, a)) == 2
    for ids in ([a], [a, a], [a, b, c], [a, str(uuid.uuid4())]):
        stale = client.put("/departments/order", json={"department_ids": ids})
        assert (stale.status_code, stale.json()["detail"]) == (409, "departments_changed")


# --- the archived department of an order


def _archive(engine: Engine, department: uuid.UUID) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE departments SET archived_at = now() WHERE id = :i"), {"i": department}
        )


def test_an_archived_department_stops_the_confirmation_until_another_is_chosen(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    other = _insert(test_engine, "departments", name="Demo Other", sort_order=9)
    draft = _create(client, _example(world))
    _archive(test_engine, world["department"])
    refused = _confirm(client, draft)
    assert refused.status_code == 422
    blocking = [f for f in refused.json()["detail"]["findings"] if f["severity"] == "blocking"]
    assert [(f["code"], f["path"]) for f in blocking] == [("archived_department", "department_id")]
    # the draft is still saved with it, and another department opens the way
    noted = _put(client, draft, note_internal="Demo")
    assert noted.status_code == 200, noted.text
    chosen = _put(client, noted.json(), department_id=str(other), department_source="manual")
    assert _confirm(client, chosen.json()).status_code == 200


def test_a_confirmed_order_keeps_its_archived_department(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _archive(test_engine, world["department"])
    read = client.get(f"/orders/{order['id']}").json()
    assert not {"archived_department", "no_departments"} & {f["code"] for f in read["findings"]}
    assert _put(client, read, note_internal="Demo").status_code == 200


# --- the order list


def test_the_list_filters_by_department_and_direction(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    other = _insert(test_engine, "departments", name="Demo Other", sort_order=9)
    mill, warehouse = str(world["mill"]), str(world["warehouse"])  # FI and DE

    def order(pickup: str | None, delivery: str | None, **kw: Any) -> str:
        body = _example(world, pickup_location_id=pickup, delivery_location_id=delivery, **kw)
        body |= {"customer_reference": str(uuid.uuid4())}
        order_id: str = _create(client, body)["id"]
        return order_id

    ids = {
        "export": order(mill, warehouse),
        "import": order(warehouse, mill, department_id=str(other), department_source="manual"),
        "domestic": order(mill, mill),
        "foreign": order(warehouse, warehouse),
        None: order(mill, None),
    }

    def listed(**params: Any) -> list[dict[str, Any]]:
        response = client.get("/orders", params=params)
        assert response.status_code == 200, response.text
        items: list[dict[str, Any]] = response.json()["items"]
        assert response.json()["total"] == len(items)
        return items

    assert {item["id"]: item["direction"] for item in listed()} == {
        order_id: direction for direction, order_id in ids.items()
    }
    for direction, order_id in ids.items():
        if direction is not None:
            assert [item["id"] for item in listed(direction=direction)] == [order_id]
    assert client.get("/orders", params={"direction": "sideways"}).status_code == 422

    (imported,) = listed(department_id=str(other))
    assert imported["id"] == ids["import"]
    assert imported["department"] == {"id": str(other), "name": "Demo Other", "archived": False}
    assert listed(department_id=str(other), direction="export") == []
    assert listed(without_department=True) == []
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE orders SET department_id = NULL, department_source = NULL WHERE id = :i"),
            {"i": ids["export"]},
        )
    (without,) = listed(without_department=True)
    assert (without["id"], without["department"]) == (ids["export"], None)
