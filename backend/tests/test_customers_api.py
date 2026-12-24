"""The customer register and the customers' sites (D122, D141, D142, D148)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from db.models import User
from domain.roles import Role
from tests.test_orders_api import _confirm, _create, _example, _sign_in, planner, world
from tests.test_registers_db import _customer, _insert, _location

__all__ = ["planner", "world"]  # fixtures
pytestmark = pytest.mark.usefixtures("clean_registers")

ADDRESS = {"street": "Demo Street 1", "postal_code": "40100", "city": "Jyväskylä"}


@pytest.fixture
def admin(client: TestClient, add_user: Callable[..., User]) -> User:
    return _sign_in(client, add_user, Role.ADMIN)


def _new(name: str = "Demo New Oy", **kw: Any) -> dict[str, Any]:
    return {"name": name, "country": "FI", **kw}


def _site(customer: uuid.UUID | str, name: str = "Demo New Site", **kw: Any) -> dict[str, Any]:
    return {
        "customer_id": str(customer),
        "name": name,
        "country": "FI",
        "timezone": "Europe/Helsinki",
        "city": "Lahti",
        **kw,
    }


def _ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def _refused(response: Any, status: int) -> Any:
    assert response.status_code == status, response.text
    return response.json()["detail"]


def _fields(response: Any) -> dict[str, str]:
    """field -> error type of a 422 with a list."""
    return {e["loc"][-1]: e["type"] for e in _refused(response, 422)}


def _log(engine: Engine, entity: str, row_id: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT action, field, old_value, new_value FROM audit_log"
                " WHERE entity_type = :e AND entity_id = :i AND changed_by IS NOT NULL"
                " ORDER BY changed_at, field"
            ),
            {"e": entity, "i": row_id},
        )
        return [tuple(row) for row in rows]


def _site_row(engine: Engine, customer: uuid.UUID, name: str = "Demo Site", **kw: Any) -> uuid.UUID:
    return _location(engine, name, type="customer_site", customer_id=customer, **kw)


# --- roles


def test_viewers_read_and_do_not_write(
    client: TestClient, add_user: Callable[..., User], test_engine: Engine
) -> None:
    customer = _customer(test_engine, credit_limit_cents=500_000)
    site = _site_row(test_engine, customer)
    _sign_in(client, add_user, Role.VIEWER)
    for method, path, body in (
        ("POST", "/customers", _new()),
        ("PATCH", f"/customers/{customer}", {"city": "Turku"}),
        ("POST", f"/customers/{customer}/archive", None),
        ("POST", f"/customers/{customer}/unarchive", None),
        ("POST", "/customer-sites", _site(customer)),
        ("PATCH", f"/customer-sites/{site}", {"city": "Turku"}),
        ("POST", f"/customer-sites/{site}/archive", None),
        ("POST", f"/customer-sites/{site}/unarchive", None),
    ):
        assert client.request(method, path, json=body).status_code == 403, path
    assert [c["name"] for c in _ok(client.get("/customers"))["items"]] == ["Demo A Oy"]
    row = _ok(client.get(f"/customers/{customer}"))
    # the limit is hidden, and the answer tells it from "no limit"
    assert (row["name"], row["credit_limit"], row["credit_limit_visible"]) == (
        "Demo A Oy",
        None,
        False,
    )
    assert _ok(client.get(f"/customer-sites/{site}"))["customer"]["name"] == "Demo A Oy"


def test_what_a_planner_may_not_change(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine, credit_limit_cents=500_000)
    own = _customer(test_engine, "Demo Freight Oy", type="own_company")
    path = f"/customers/{customer}"
    row = _ok(client.get(path))
    assert (row["credit_limit"], row["credit_limit_visible"]) == ("5000.00", True)
    # the same limit sent back is no change
    assert (
        _ok(client.patch(path, json={"credit_limit": "5000", "city": "Turku"}))["city"] == "Turku"
    )
    for value in ("6000", None):
        refused = client.patch(path, json={"credit_limit": value})
        assert _refused(refused, 403) == "credit_limit_admin_only"
    refused = client.post("/customers", json=_new(credit_limit="1"))
    assert _refused(refused, 403) == "credit_limit_admin_only"
    refused = client.patch(f"/customers/{own}", json={"city": "Turku"})
    assert _refused(refused, 403) == "own_company_admin_only"
    assert client.post(f"{path}/archive").status_code == 403
    # but archives and restores a site
    site = _site_row(test_engine, customer)
    assert _ok(client.post(f"/customer-sites/{site}/archive"))["archived_at"]
    assert _ok(client.post(f"/customer-sites/{site}/unarchive"))["archived_at"] is None


def test_unknown_rows_and_other_places_are_404(
    client: TestClient, admin: User, test_engine: Engine
) -> None:
    depot = _location(test_engine)
    for path in (f"/customers/{uuid.uuid4()}", f"/customer-sites/{depot}"):
        assert client.get(path).status_code == 404
        assert client.patch(path, json={}).status_code == 404
        assert client.post(f"{path}/archive").status_code == 404
        assert client.post(f"{path}/unarchive").status_code == 404


# --- customers


def test_add_and_edit_a_customer_with_the_change_log(
    client: TestClient, admin: User, test_engine: Engine
) -> None:
    department = _insert(test_engine, "departments", name="Demo Department")
    company = _customer(test_engine, "Demo Group Oy")
    body = _new(
        "  Demo New Oy ",
        **ADDRESS,
        business_id="DEMO-1",
        vat_id="fi 12345678",
        eori="FI123",
        billing_street="Demo Box 1",
        billing_city="Jyväskylä",
        payment_terms_days=0,
        credit_limit="1500.5",
        note_internal="Demo first line\nsecond line",
        default_delivery_time_type="TERMIN",
        po_required=True,
        default_department_id=str(department),
        invoice_customer_id=str(company),
    )
    row = _ok(client.post("/customers", json=body), 201)
    assert (row["name"], row["type"], row["site"]) == ("Demo New Oy", "customer", None)
    assert (row["vat_id"], row["credit_limit"]) == ("FI12345678", "1500.50")
    assert row["default_department"]["name"] == "Demo Department"
    assert row["invoice_customer"]["name"] == "Demo Group Oy"

    # a partial change touches only its own fields
    path = f"/customers/{row['id']}"
    changed = _ok(client.patch(path, json={"credit_limit": "2000", "eori": " "}))
    assert (changed["credit_limit"], changed["eori"], changed["po_required"]) == (
        "2000.00",
        None,
        True,
    )
    log = _log(test_engine, "customer", row["id"])
    assert log[0][:2] == ("create", None)
    assert log[0][3]["credit_limit_cents"] == 150050
    assert log[1:] == [
        ("update", "credit_limit_cents", 150050, 200000),
        ("update", "eori", "FI123", None),
    ]
    item = next(c for c in _ok(client.get("/customers"))["items"] if c["id"] == row["id"])
    assert (item["department_name"], item["invoice_customer_name"]) == (
        "Demo Department",
        "Demo Group Oy",
    )
    for term in ("jyväs", "40100", "demo-1", "new"):
        found = _ok(client.get("/customers", params={"search": term}))["items"]
        assert [c["name"] for c in found] == ["Demo New Oy"], term


def test_the_field_errors_have_stable_types(client: TestClient, admin: User) -> None:
    bad = client.post(
        "/customers",
        json={
            "name": " ",
            "country": "FI",
            "postal_code": "123",
            "vat_id": "?",
            "eori": "?",
            "billing_postal_code": "9",
        },
    )
    assert _fields(bad) == {
        "name": "required",
        "postal_code": "postal_code",
        "vat_id": "vat_id",
        "eori": "eori",
        "billing_postal_code": "postal_code",
    }
    missing = client.post("/customers", json={"name": "Demo"})
    assert _fields(missing) == {"country": "missing"}
    # a foreign billing address follows its own country
    billing = {"billing_street": "Demo Box 1", "billing_city": "Malmö", "billing_country": "SE"}
    _ok(client.post("/customers", json=_new(**billing, billing_postal_code="1")), 201)
    # a partial billing address is no address (D122)
    for part in ({"billing_city": "Malmö"}, {"billing_country": "SE"}):
        refused = client.post("/customers", json=_new("Demo Partial Oy", **part))
        assert [e["type"] for e in _refused(refused, 422)] == ["billing_address"]
    row = _ok(client.get("/customers"))["items"][0]
    changed = client.patch(f"/customers/{row['id']}", json={"billing_country": None})
    assert _fields(changed) == {"billing_postal_code": "postal_code"}


def test_the_department_and_the_paying_company_must_be_active(
    client: TestClient, admin: User, test_engine: Engine
) -> None:
    now = "2026-12-01T00:00:00Z"
    old_department = _insert(test_engine, "departments", name="Demo Old", archived_at=now)
    old_company = _customer(test_engine, "Demo Old Oy", archived_at=now)
    own = _customer(test_engine, "Demo Freight Oy", type="own_company")
    customer = _customer(
        test_engine, default_department_id=old_department, invoice_customer_id=old_company
    )
    path = f"/customers/{customer}"
    # the ones archived since stay on the customer
    kept = _ok(client.patch(path, json={"city": "Turku"}))
    assert kept["default_department"]["archived"] and kept["invoice_customer"]["archived"]
    _ok(client.patch(path, json={"default_department_id": None, "invoice_customer_id": None}))
    for change, code in (
        ({"default_department_id": str(old_department)}, "department_inactive"),
        ({"invoice_customer_id": str(old_company)}, "invoice_customer_inactive"),
        ({"invoice_customer_id": str(customer)}, "invoice_customer_self"),
        ({"invoice_customer_id": str(own)}, "invoice_customer_is_own_company"),
    ):
        assert _refused(client.patch(path, json=change), 422) == code
    refused = client.patch(f"/customers/{own}", json={"invoice_customer_id": str(customer)})
    assert _refused(refused, 422) == "invoice_customer_own_company"


def test_archive_and_restore_a_customer(
    client: TestClient, admin: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    site = _site_row(test_engine, customer)
    own = _customer(test_engine, "Demo Freight Oy", type="own_company")
    assert _refused(client.post(f"/customers/{own}/archive"), 409) == "own_company"
    path = f"/customers/{customer}"
    first = _ok(client.post(f"{path}/archive"))["archived_at"]
    assert _ok(client.post(f"{path}/archive"))["archived_at"] == first
    assert _refused(client.patch(path, json={"city": "Turku"}), 409) == "row_archived"
    # the site stays, but no new one comes and an archived one is not restored under it
    assert _ok(client.get(f"/customer-sites/{site}"))["archived_at"] is None
    assert (
        _refused(client.post("/customer-sites", json=_site(customer)), 422) == "customer_inactive"
    )
    other = _site_row(test_engine, _customer(test_engine, "Demo B Oy"), "Demo B Site")
    moved = client.patch(
        f"/customer-sites/{other}", json={"customer_id": str(customer), "city": "Turku"}
    )
    assert _refused(moved, 422) == "customer_inactive"
    _ok(client.post(f"/customer-sites/{site}/archive"))
    refused = client.post(f"/customer-sites/{site}/unarchive")
    assert _refused(refused, 409) == "customer_archived"
    assert _ok(client.post(f"{path}/unarchive"))["archived_at"] is None
    log = _log(test_engine, "customer", str(customer))
    assert [row[1] for row in log] == ["archived_at", "archived_at"]


def test_a_change_of_the_customer_does_not_change_its_order(
    client: TestClient, admin: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    other = _insert(test_engine, "departments", name="Demo Other")
    company = _customer(test_engine, "Demo Group Oy")
    order = _ok(_confirm(client, _create(client, _example(world))))
    change = {"default_department_id": str(other), "invoice_customer_id": str(company)}
    _ok(client.patch(f"/customers/{world['customer']}", json=change))
    after = _ok(client.get(f"/orders/{order['id']}"))
    # what would be suggested today is shown beside the order's own payer
    assert after.pop("payer_suggestion")["customer_name"] == "Demo Group Oy"
    assert order.pop("payer_suggestion")["customer_name"] == "Demo Paper Oy"
    assert after == order


# --- the site of a new customer


def test_a_new_customer_with_its_site_in_one_save(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    body = _new(country="NO", street="Demo Street 1", city="Oslo", create_site=True)
    row = _ok(client.post("/customers", json=body), 201)
    site = row["site"]
    assert (site["name"], site["address"], site["city"]) == (
        "Demo New Oy, Oslo",
        "Demo Street 1",
        "Oslo",
    )
    assert (site["customer"]["id"], site["timezone"]) == (row["id"], "Europe/Oslo")
    with test_engine.connect() as conn:
        saves = conn.execute(text("SELECT count(DISTINCT request_id) FROM audit_log")).scalar_one()
    assert saves == 1


def test_the_site_needs_a_city_and_a_time_zone(client: TestClient, planner: User) -> None:
    body = _new(country="PT", create_site=True)
    assert _fields(client.post("/customers", json=body)) == {
        "city": "required",
        "site_timezone": "required",
    }
    # a missing street is only a warning in the form
    body |= {"city": "Lisboa", "site_timezone": "Europe/Nowhere"}
    assert _fields(client.post("/customers", json=body)) == {"site_timezone": "time_zone"}
    body |= {"site_timezone": "Europe/Lisbon", "site_name": "Demo Yard"}
    assert _ok(client.post("/customers", json=body), 201)["site"]["name"] == "Demo Yard"


def test_a_refused_site_saves_no_customer(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    _location(test_engine, "Demo Yard")  # a depot has the name
    body = _new(**ADDRESS, create_site=True, site_name="Demo Yard")
    problem = _refused(client.post("/customers", json=body), 409)
    assert problem["code"] == "name_taken" and problem["customers"] == []
    assert [(s["name"], s["editable"]) for s in problem["sites"]] == [("Demo Yard", False)]
    assert _ok(client.get("/customers"))["total"] == 0


# --- duplicates


def test_a_likely_duplicate_warns_once_and_can_be_saved(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    old = _customer(test_engine, "Demo Paper Oy", archived_at="2026-12-01T00:00:00Z", **ADDRESS)
    site = _site_row(
        test_engine, old, address="Demo street 1", city="Jyväskylä", postal_code="40100"
    )
    body = _new("DEMO PAPER", **ADDRESS, create_site=True)
    problem = _refused(client.post("/customers", json=body), 409)
    assert problem["code"] == "possible_duplicates"
    (match,) = problem["customers"]
    assert (match["id"], match["archived"], match["reasons"]) == (
        str(old),
        True,
        ["name", "address"],
    )
    (place,) = problem["sites"]
    assert (place["id"], place["customer_name"], place["reasons"]) == (
        str(site),
        "Demo Paper Oy",
        ["address"],
    )
    # accepting covers only what was shown
    half = client.post("/customers", json=body | {"accepted_duplicates": [str(old)]})
    assert _refused(half, 409)["code"] == "possible_duplicates"
    accepted = body | {"accepted_duplicates": [str(old), str(site)]}
    row = _ok(client.post("/customers", json=accepted), 201)

    again = _site(row["id"], "Demo Other Site", address="Demo Street 1", city="Jyväskylä")
    problem = _refused(client.post("/customer-sites", json=again), 409)
    assert {s["id"] for s in problem["sites"]} == {str(site), row["site"]["id"]}
    accepted_ids = [s["id"] for s in problem["sites"]]
    _ok(client.post("/customer-sites", json=again | {"accepted_duplicates": accepted_ids}), 201)


def test_an_edit_warns_when_what_is_compared_changes(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    old = _customer(test_engine, "Demo Paper Oy", business_id="1234567-8", **ADDRESS)
    row = _customer(test_engine, "Demo B Oy")
    path = f"/customers/{row}"
    changes: tuple[tuple[dict[str, str], list[str]], ...] = (
        ({"name": "Demo Paper Oy Tampere", "city": "Tampere"}, ["name"]),
        ({"street": "Demo Street 1", "city": "Jyväskylä"}, ["address"]),
        ({"business_id": "12345678"}, ["business_id"]),
        ({"vat_id": "FI12345678"}, ["business_id"]),
    )
    for change, reasons in changes:
        problem = _refused(client.patch(path, json=change), 409)
        assert problem["code"] == "possible_duplicates", change
        assert [(c["id"], c["reasons"]) for c in problem["customers"]] == [(str(old), reasons)]
    accepted: dict[str, Any] = {"vat_id": "FI12345678", "accepted_duplicates": [str(old)]}
    assert _ok(client.patch(path, json=accepted))["vat_id"] == "FI12345678"
    # nothing compared changes: no warning, and the row never matches itself
    _ok(client.patch(path, json={"vat_id": "FI12345678", "po_required": True}))
    assert client.patch(path, json={"accepted_duplicates": None}).status_code == 422
    assert {entry[1] for entry in _log(test_engine, "customer", str(row))} == {
        "vat_id",
        "po_required",
    }

    site = _site_row(test_engine, old, "Demo Paper Turku", city="Turku")
    other = _ok(client.post("/customer-sites", json=_site(row, "Demo Paper Kuopio")), 201)
    other_path = f"/customer-sites/{other['id']}"
    _ok(client.patch(other_path, json={"city": "Kuopio"}))
    problem = _refused(client.patch(other_path, json={"name": "Demo Paper", "city": "Turku"}), 409)
    assert [(s["id"], s["reasons"]) for s in problem["sites"]] == [(str(site), ["name"])]
    accepted = {"name": "Demo Paper", "city": "Turku", "accepted_duplicates": [str(site)]}
    assert _ok(client.patch(other_path, json=accepted))["city"] == "Turku"


def test_exactly_the_same_name_is_refused_also_when_accepted(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    old = _customer(test_engine, "Demo Paper Oy", city="Turku", archived_at="2026-12-01T00:00:00Z")
    other = _customer(test_engine, "Demo B Oy")
    body = _new("Demo Paper Oy ", accepted_duplicates=[str(old)])
    for response in (
        client.post("/customers", json=body),
        client.patch(f"/customers/{other}", json={"name": "Demo Paper Oy"}),
    ):
        problem = _refused(response, 409)
        assert problem["code"] == "name_taken"
        (row,) = problem["customers"]
        assert (row["id"], row["city"], row["archived"]) == (str(old), "Turku", True)
    # the row's own name is no conflict
    _ok(client.patch(f"/customers/{other}", json={"name": "Demo B Oy", "city": "Oulu"}))


# --- sites


def test_add_and_edit_a_site_with_the_change_log(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    row = _ok(client.post("/customer-sites", json=_site(customer, has_loading_dock=True)), 201)
    path = f"/customer-sites/{row['id']}"
    changed = _ok(client.patch(path, json={"requires_pickup_reference": True, "city": "Turku"}))
    assert changed["requires_pickup_reference"] and changed["has_loading_dock"]
    log = _log(test_engine, "location", row["id"])
    assert [entry[:2] for entry in log] == [
        ("create", None),
        ("update", "city"),
        ("update", "requires_pickup_reference"),
    ]
    listed = _ok(client.get("/customer-sites", params={"search": "demo a"}))["items"]
    assert [(s["name"], s["customer_name"]) for s in listed] == [("Demo New Site", "Demo A Oy")]
    found = _ok(client.get("/lookups/locations", params={"search": "turku"}))["items"]
    assert found[0]["requires_pickup_reference"] is True

    dock = _refused(client.patch(path, json={"tail_lift_required": True}), 422)
    assert dock[0]["type"] == "dock_and_tail_lift"
    pair = _refused(client.patch(path, json={"latitude": "60.1"}), 422)
    assert pair[0]["type"] == "coordinates_pair"
    assert _fields(client.patch(path, json={"timezone": "Nowhere"})) == {"timezone": "time_zone"}
    assert client.patch(path, json={"timezone": None}).status_code == 422
    _ok(client.post(f"{path}/archive"))
    assert _refused(client.patch(path, json={"city": "Oulu"}), 409) == "row_archived"


def test_the_city_is_required_on_a_new_site_and_on_an_edit(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine)
    for city in (None, "  "):
        new = client.post("/customer-sites", json=_site(customer, city=city))
        assert _fields(new) == {"city": "required"}
    body = _site(customer)
    del body["city"]
    assert _fields(client.post("/customer-sites", json=body)) == {"city": "required"}
    # an old row without one is read and archived as before, and gets it on the next edit
    path = f"/customer-sites/{_site_row(test_engine, customer)}"
    assert _ok(client.get(path))["city"] is None
    _ok(client.post(f"{path}/archive"))
    _ok(client.post(f"{path}/unarchive"))
    edit = {"booking_required": True}
    assert _fields(client.patch(path, json=edit)) == {"city": "required"}
    assert _ok(client.patch(path, json=edit | {"city": "Turku"}))["address"] is None


def test_the_opening_hours_survive_an_edit(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    site = _site_row(test_engine, _customer(test_engine), opening_hours='{"mon": []}')
    _ok(client.patch(f"/customer-sites/{site}", json={"city": "Turku"}))
    with test_engine.connect() as conn:
        assert conn.execute(text("SELECT opening_hours FROM locations")).scalar_one() == {"mon": []}


def test_nul_in_a_search_is_refused(client: TestClient, planner: User) -> None:
    for path in ("/customers", "/customer-sites", "/orders", "/lookups/customers", "/trucks"):
        assert client.get(path, params={"search": "a\x00"}).status_code == 422, path


def test_the_time_zone_suggestion(
    client: TestClient, planner: User, clean_reference: None, test_engine: Engine
) -> None:
    def suggest(country: str) -> Any:
        return _ok(client.get("/lookups/time-zone", params={"country": country}))["timezone"]

    # without a row in the register: the country's only zone, or none when it has several
    assert (suggest("NO"), suggest("DE")) == ("Europe/Oslo", None)
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO countries (code, name_en, name_fi, time_zone, currency, eu_member)"
                " VALUES ('DE', 'Germany', 'Saksa', 'Europe/Berlin', 'EUR', true)"
            )
        )
    assert (suggest("NO"), suggest("DE")) == ("Europe/Oslo", "Europe/Berlin")
    assert client.get("/lookups/time-zone", params={"country": "no"}).status_code == 422
