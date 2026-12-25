"""Contact persons (D123, D150): maintenance, the primary contact, what a viewer sees and a change
log without personal data; and the carrier list."""

import json
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from db.models import User
from domain.roles import Role
from tests.test_customers_api import _fields, _log, _ok, _refused, admin
from tests.test_orders_api import _create, _example, _sign_in, planner, world
from tests.test_registers_db import _carrier, _customer, _insert, _location, _own_carrier

__all__ = ["admin", "planner", "world"]  # fixtures
pytestmark = pytest.mark.usefixtures("clean_registers")

HIDDEN = {"redacted": True}
PERSON = {
    "name": "Demo Contact Laine",
    "title": "Demo Coordinator",
    "role": "orders",
    "phone": "+999 100 0101",
    "email": "laine@demo.example.com",
    "language": "fi",
}


def _add(client: TestClient, customer: uuid.UUID, **kw: Any) -> dict[str, Any]:
    body = {**PERSON, "customer_id": str(customer), **kw}
    row: dict[str, Any] = _ok(client.post("/contacts", json=body), 201)
    return row


def _list(client: TestClient, customer: uuid.UUID, **params: Any) -> dict[str, Any]:
    answer: dict[str, Any] = _ok(
        client.get("/contacts", params={"customer_id": str(customer), **params})
    )
    return answer


def _primary(client: TestClient, customer: uuid.UUID) -> dict[str, str]:
    """role -> the name of its primary contact."""
    return {c["role"]: c["name"] for c in _list(client, customer)["items"] if c["is_primary"]}


# --- add, edit and read


def test_add_edit_and_list_contacts_of_each_subject(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    subjects = {
        "customer_id": customer,
        "carrier_id": _carrier(test_engine, country="SE"),
        "location_id": _location(
            test_engine, type="terminal", country="CH", loading_docks=1, cold_storage=False
        ),
    }
    languages = {}
    for column, subject in subjects.items():
        created = _ok(client.post("/contacts", json={**PERSON, column: str(subject)}), 201)
        listed = _ok(client.get("/contacts", params={column: str(subject)}))
        assert listed["items"] == [created]
        assert listed["can_edit"] is True
        assert "en" in listed["languages"]
        languages[column] = listed["suggested_language"]
        assert created["contact_details_visible"] is True
        assert {k: created[k] for k in PERSON} == PERSON
    assert languages == {"customer_id": "fi", "carrier_id": "sv", "location_id": None}

    row = _list(client, customer)["items"][0]
    path = f"/contacts/{row['id']}"
    changed = _ok(client.patch(path, json={"name": " Demo Dispatch ", "title": " ", "phone": None}))
    assert (changed["name"], changed["title"], changed["phone"]) == ("Demo Dispatch", None, None)
    assert changed["email"] == PERSON["email"]


def test_missing_details_do_not_stop_a_save(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    body = {"customer_id": str(_customer(test_engine)), "name": "Demo Dispatch", "role": "customs"}
    row = _ok(client.post("/contacts", json=body), 201)
    assert (row["phone"], row["email"], row["language"], row["is_primary"]) == (
        None,
        None,
        None,
        False,
    )


def test_field_errors_have_stable_types(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = str(_customer(test_engine))
    bad = {**PERSON, "customer_id": customer, "name": " ", "phone": "12", "email": "demo"}
    expected = {"name": "required", "phone": "phone", "email": "email", "language": "language"}
    assert _fields(client.post("/contacts", json={**bad, "language": "F1"})) == expected
    for subjects in ({}, {"customer_id": customer, "carrier_id": customer}):
        assert client.post("/contacts", json={**PERSON, **subjects}).status_code == 422
        assert client.get("/contacts", params=subjects).status_code == 422
    row = _add(client, uuid.UUID(customer))
    path = f"/contacts/{row['id']}"
    for body in ({"name": None}, {"role": None}, {"is_primary": None}, {"customer_id": customer}):
        assert client.patch(path, json=body).status_code == 422, body


def test_unknown_rows_are_404(client: TestClient, planner: User) -> None:
    missing = uuid.uuid4()
    assert client.get("/contacts", params={"customer_id": str(missing)}).status_code == 404
    assert client.post("/contacts", json={**PERSON, "carrier_id": str(missing)}).status_code == 404
    assert client.patch(f"/contacts/{missing}", json={}).status_code == 404
    for action in ("archive", "unarchive"):
        assert client.post(f"/contacts/{missing}/{action}").status_code == 404


# --- the primary contact


def test_one_primary_contact_per_role(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    first = _add(client, customer, name="Demo First", is_primary=True)
    second = _add(client, customer, name="Demo Second")
    _add(client, customer, name="Demo Bills", role="invoicing", is_primary=True)
    assert _primary(client, customer) == {"orders": "Demo First", "invoicing": "Demo Bills"}

    # Choosing the second one takes the mark from the first in the same save.
    _ok(client.patch(f"/contacts/{second['id']}", json={"is_primary": True}))
    assert _primary(client, customer) == {"orders": "Demo Second", "invoicing": "Demo Bills"}
    with test_engine.connect() as conn:
        saves = conn.execute(
            text(
                "SELECT count(*), count(DISTINCT request_id) FROM audit_log"
                " WHERE field = 'is_primary' AND entity_id IN (:a, :b)"
            ),
            {"a": first["id"], "b": second["id"]},
        ).one()
    assert tuple(saves) == (2, 1)

    # So does a new contact, and a primary one that moves to another role.
    third = _add(client, customer, name="Demo Third", is_primary=True)
    assert _primary(client, customer)["orders"] == "Demo Third"
    _ok(client.patch(f"/contacts/{third['id']}", json={"role": "invoicing"}))
    assert _primary(client, customer) == {"invoicing": "Demo Third"}


def test_two_choices_at_once_leave_one_primary(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    rows = [_add(client, customer, name=f"Demo {n}") for n in range(4)]

    def choose(row: dict[str, Any]) -> int:
        return client.patch(f"/contacts/{row['id']}", json={"is_primary": True}).status_code

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(choose, rows)) == [200] * 4
    assert len([c for c in _list(client, customer)["items"] if c["is_primary"]]) == 1


def test_archiving_removes_the_mark_and_chooses_no_new_one(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    first = _add(client, customer, name="Demo First", is_primary=True)
    _add(client, customer, name="Demo Second")
    path = f"/contacts/{first['id']}"
    archived = _ok(client.post(f"{path}/archive"))
    assert archived["archived_at"]
    # Archiving again keeps the time.
    assert _ok(client.post(f"{path}/archive")) == archived
    assert _primary(client, customer) == {}
    assert [c["name"] for c in _list(client, customer)["items"]] == ["Demo Second"]
    rows = _list(client, customer, include_archived=True)["items"]
    assert [c["name"] for c in rows] == ["Demo Second", "Demo First"]
    assert _refused(client.patch(path, json={"title": "Demo"}), 409) == "row_archived"
    assert _ok(client.post(f"{path}/unarchive"))["archived_at"] is None
    assert _primary(client, customer) == {}


def test_an_order_keeps_an_archived_contact(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    contact = _add(client, world["customer"])
    order = _create(client, _example(world, contact_id=contact["id"]))
    _ok(client.post(f"/contacts/{contact['id']}/archive"))
    row = _ok(client.get(f"/orders/{order['id']}"))
    assert row["names"]["contact"] == {
        "id": contact["id"],
        "name": PERSON["name"],
        "archived": True,
    }
    # A former contact is named in the order's history, which has only the id.
    body = _example(world, expected_updated_at=row["updated_at"])
    _ok(client.put(f"/orders/{order['id']}", json=body))
    history = _ok(client.get(f"/orders/{order['id']}/history"))
    assert history["names"][contact["id"]] == PERSON["name"]


def test_the_order_lookup_lists_the_contacts_for_orders_first(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    _add(client, customer, name="Demo A Customs", role="customs", is_primary=True)
    _add(client, customer, name="Demo B Orders")
    _add(client, customer, name="Demo C Orders", is_primary=True)
    found = _ok(client.get("/lookups/contacts", params={"customer_id": str(customer)}))
    names = [c["name"] for c in found["items"]]
    assert names == ["Demo C Orders", "Demo B Orders", "Demo A Customs"]


def test_the_customer_lookup_tells_the_primary_contact_for_orders(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    _add(client, customer, name="Demo A Invoicing", role="invoicing", is_primary=True)
    _add(client, customer, name="Demo B Orders")

    def offered() -> list[Any]:
        return [c["orders_contact"] for c in _ok(client.get("/lookups/customers"))["items"]]

    assert offered() == [None]  # only a primary one, and only the one for orders
    primary = _add(client, customer, name="Demo C Orders", is_primary=True)
    expected = {"id": primary["id"], "name": "Demo C Orders", "title": primary["title"]}
    assert offered() == [expected]  # one row for the customer, no phone or email
    _ok(client.post(f"/contacts/{primary['id']}/archive"))
    assert offered() == [None]


# --- roles


def test_the_own_companys_contacts_are_an_admins(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    own = _customer(test_engine, "Demo Freight Oy", type="own_company", country="SE")
    carrier = _own_carrier(test_engine, own)
    subjects = {"customer_id": str(own), "carrier_id": str(carrier)}
    row = _insert(test_engine, "contacts", customer_id=own, name="Demo Own", role="other")
    _sign_in(client, add_user, Role.PLANNER)
    for column, subject in subjects.items():
        assert _ok(client.get("/contacts", params={column: subject}))["can_edit"] is False
        refused = client.post("/contacts", json={**PERSON, column: subject})
        assert _refused(refused, 403) == "own_company_admin_only"
    assert client.patch(f"/contacts/{row}", json={"title": "Demo"}).status_code == 403
    for action in ("archive", "unarchive"):
        assert client.post(f"/contacts/{row}/{action}").status_code == 403
    _sign_in(client, add_user, Role.ADMIN)
    for column, subject in subjects.items():
        listed = _ok(client.get("/contacts", params={column: subject}))
        # the own carrier's country is the own company's (D73)
        assert (listed["can_edit"], listed["suggested_language"]) == (True, "sv")
        _ok(client.post("/contacts", json={**PERSON, column: subject}), 201)


def test_contacts_of_an_archived_subject_are_only_read(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    row = _add(client, customer)
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE customers SET archived_at = now()"))
    listed = _list(client, customer)
    assert (len(listed["items"]), listed["can_edit"]) == (1, False)
    body = {**PERSON, "customer_id": str(customer)}
    assert _refused(client.post("/contacts", json=body), 409) == "subject_archived"
    for refused in (
        client.patch(f"/contacts/{row['id']}", json={"title": "Demo"}),
        client.post(f"/contacts/{row['id']}/archive"),
        client.post(f"/contacts/{row['id']}/unarchive"),
    ):
        assert _refused(refused, 409) == "subject_archived"


def test_a_viewer_sees_no_phone_or_email_in_any_answer(
    client: TestClient, add_user: Callable[..., User], world: dict[str, uuid.UUID]
) -> None:
    customer = world["customer"]
    writer = _sign_in(client, add_user, Role.PLANNER)
    contact = _add(client, customer, is_primary=True)
    order = _create(client, _example(world, contact_id=contact["id"]))
    paths = (
        f"/contacts?customer_id={customer}&include_archived=true",
        f"/lookups/contacts?customer_id={customer}",
        f"/lookups/contacts?customer_id={customer}&search=laine",
        f"/orders/{order['id']}",
        f"/orders/{order['id']}/history",
        "/orders",
    )
    secrets = (PERSON["phone"], PERSON["email"], writer.email)

    def answers() -> str:
        return "".join(json.dumps(_ok(client.get(path))) for path in paths)

    seen = answers()
    assert all(secret in seen for secret in secrets)

    _sign_in(client, add_user, Role.VIEWER)
    seen = answers()
    assert not any(secret in seen for secret in secrets)
    listed = _list(client, customer)
    assert listed["can_edit"] is False
    for row in (
        listed["items"][0],
        _ok(client.get("/lookups/contacts", params={"customer_id": str(customer)}))["items"][0],
    ):
        # The answer says that they are hidden; the rest is shown.
        assert (row["phone"], row["email"], row["contact_details_visible"]) == (None, None, False)
        assert {k: row[k] for k in ("name", "title", "role", "language")} == {
            k: PERSON[k] for k in ("name", "title", "role", "language")
        }
    # A phone number or an address is no search word either.
    for secret in (PERSON["phone"], PERSON["email"]):
        params = {"customer_id": str(customer), "search": secret}
        assert _ok(client.get("/lookups/contacts", params=params))["items"] == []
    group = _ok(client.get(f"/orders/{order['id']}/history"))["items"][0]
    assert (group["changed_by_email"], group["changed_by_visible"]) == (None, False)
    assert group["changed_by"]

    path = f"/contacts/{contact['id']}"
    for method, url, body in (
        ("POST", "/contacts", {**PERSON, "customer_id": str(customer)}),
        ("PATCH", path, {"title": "Demo"}),
        ("POST", f"{path}/archive", None),
        ("POST", f"{path}/unarchive", None),
    ):
        assert client.request(method, url, json=body).status_code == 403, url


# --- the change log (D129, D150)


def test_the_change_log_has_no_personal_data(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    row = _add(client, customer)
    path = f"/contacts/{row['id']}"
    changes = {
        "name": "Demo Contact Virta",
        "title": None,
        "phone": "+999 100 0999",
        "email": "virta@demo.example.com",
        "language": "sv",
        "role": "customs",
    }
    _ok(client.patch(path, json=changes))
    _ok(client.post(f"{path}/archive"))
    _ok(client.post(f"{path}/unarchive"))
    log = _log(test_engine, "contact", row["id"])
    created = log[0]
    assert (created[0], created[1], created[2]) == ("create", None, None)
    assert created[3] == {
        "name": HIDDEN,
        "title": HIDDEN,
        "phone": HIDDEN,
        "email": HIDDEN,
        "role": "orders",
        "language": "fi",
        "is_primary": False,
        "archived_at": None,
        "customer_id": str(customer),
        "carrier_id": None,
        "location_id": None,
    }
    updates = {field: (old, new) for _, field, old, new in log[1:7]}
    assert updates == {
        "name": (HIDDEN, HIDDEN),
        "title": (HIDDEN, HIDDEN),
        "phone": (HIDDEN, HIDDEN),
        "email": (HIDDEN, HIDDEN),
        "language": ("fi", "sv"),
        "role": ("orders", "customs"),
    }
    assert [entry[1] for entry in log[7:]] == ["archived_at", "archived_at"]
    with test_engine.connect() as conn:
        everything = str(conn.execute(text("SELECT audit_log::text FROM audit_log")).all())
    for value in (*PERSON.values(), *changes.values()):
        if value is not None and value not in ("orders", "customs", "fi", "sv"):
            assert value not in everything


# --- the carrier list


def test_the_carrier_list(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    own = _customer(test_engine, "Demo Freight Oy", type="own_company", country="SE")
    _own_carrier(test_engine, own)
    _carrier(test_engine, "Demo B Oy")
    _carrier(test_engine, "Demo A Trans", agreement="spot", country="DE")
    _carrier(test_engine, "Demo Old Oy", archived_at="2026-01-01T00:00:00Z")
    _sign_in(client, add_user, Role.VIEWER)
    page = _ok(client.get("/carriers"))
    assert [(c["name"], c["type"], c["agreement"], c["country"]) for c in page["items"]] == [
        ("Demo Freight Oy", "own", None, "SE"),
        ("Demo A Trans", "subcontractor", "spot", "DE"),
        ("Demo B Oy", "subcontractor", "contract", "FI"),
    ]
    assert page["total"] == 3
    found = _ok(client.get("/carriers", params={"search": "freight"}))
    assert [c["name"] for c in found["items"]] == ["Demo Freight Oy"]
    assert _ok(client.get("/carriers", params={"include_archived": True}))["total"] == 4
