"""Order API of 2C-1b (D130, D131, D138): access, the draft-to-cancel path, editing, findings,
history, the list and the lookups."""

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from db.models import User
from db.order_codes import allocate_order_code
from domain.roles import Role
from tests.conftest import CSRF_HEADERS, PASSWORD
from tests.test_holds_db import _hold
from tests.test_registers_db import _customer, _insert, _location

pytestmark = pytest.mark.usefixtures("clean_registers")


def _sign_in(client: TestClient, add_user: Callable[..., User], role: Role = Role.PLANNER) -> User:
    user = add_user(email=f"{role.value}@demo.example.com", role=role)
    response = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 204
    return user


@pytest.fixture
def planner(client: TestClient, add_user: Callable[..., User]) -> User:
    return _sign_in(client, add_user)


@pytest.fixture
def world(test_engine: Engine) -> dict[str, uuid.UUID]:
    """The demo example's parties and places (D130): a paper mill to a German warehouse."""
    department = _insert(test_engine, "departments", name="Yleisrahti, kansainvälinen")
    shipper = _customer(test_engine, "Demo Paper Oy", default_department_id=department)
    consignee = _customer(test_engine, "Demo Papier GmbH", country="DE")
    return {
        "department": department,
        "customer": shipper,
        "consignee": consignee,
        "mill": _location(test_engine, "Demo Paper Mill Site"),
        "warehouse": _location(
            test_engine, "Demo Papier Lager Site", country="DE", timezone="Europe/Berlin"
        ),
    }


def _example(world: dict[str, uuid.UUID], **kw: Any) -> dict[str, Any]:
    """20 EUR pallets, 5 000 kg, not stackable: 8.0 LDM, chargeable weight 14 800 kg."""
    return {
        "customer_id": str(world["customer"]),
        "shipper_customer_id": str(world["customer"]),
        "consignee_customer_id": str(world["consignee"]),
        "pickup_location_id": str(world["mill"]),
        "delivery_location_id": str(world["warehouse"]),
        "load_type": "PTL",
        "incoterm_code": "DAP",
        "incoterm_place": "Hamburg",
        "pickup": {
            "earliest_date": "2026-12-15",
            "earliest_time": "06:00:00",
            "latest_date": "2026-12-15",
            "latest_time": "12:00:00",
        },
        "delivery": {
            "earliest_date": "2026-12-17",
            "earliest_time": "08:00:00",
            "latest_date": "2026-12-17",
            "latest_time": "14:00:00",
        },
        "delivery_time_type": "TERMIN",
        "customer_reference": "DEMO-REF-1001",
        "lines": [
            {
                "description": "Demo printing paper",
                "package_type": "pallet",
                "quantity": 20,
                "pallet_type": "EUR",
                "weight_kg": "5000",
            }
        ],
        **kw,
    }


def _create(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/orders", json=body)
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def _put(client: TestClient, order: dict[str, Any], **changes: Any) -> Any:
    """PUT the order back as read, with changes."""
    body = _as_input(order) | changes
    return client.put(f"/orders/{order['id']}", json=body)


_OUTPUT_ONLY = {
    "id",
    "order_code",
    "status",
    "source",
    "quote_valid_until",
    "caused_by_order_id",
    "copied_from",
    "split_from_order_id",
    "confirmed_at",
    "confirmed_by",
    "cancel_reason",
    "reject_reason",
    "created_by",
    "created_at",
    "names",
    "updated_by",
    "updated_at",
    "metrics",
    "findings",
    "holds",
    "payer_suggestion",
    "payer_party_customer_id",  # follows the payer (D142)
    "freight_terms",  # derived from the Incoterm (D140)
    "actions",
}


def _as_input(order: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in order.items() if k not in _OUTPUT_ONLY}
    body["expected_updated_at"] = order["updated_at"]
    body["lines"] = [
        {
            k: v
            for k, v in line.items()
            if k not in {"line_no", "ldm", "pallet_places", "computed_volume_m3"}
        }
        for line in order["lines"]
    ]
    return body


def _confirm(client: TestClient, order: dict[str, Any]) -> Any:
    return client.post(
        f"/orders/{order['id']}/confirm", json={"expected_updated_at": order["updated_at"]}
    )


def _codes(findings: list[dict[str, Any]]) -> set[str]:
    return {f["code"] for f in findings}


# --- access


WRITES: tuple[tuple[str, str, Any], ...] = (
    ("post", "/orders", {}),
    ("post", "/orders/required-fields", {}),
    ("put", "/orders/{id}", {}),
    ("delete", "/orders/{id}", None),
    ("post", "/orders/{id}/confirm", {}),
    ("post", "/orders/{id}/copy", None),
    ("post", "/orders/{id}/cancel", {}),
    ("post", "/orders/{id}/move-department", {}),
)
EARLIER = "/lookups/earlier-consignees"
READS = (
    "/orders",
    "/orders/{id}",
    "/orders/{id}/history",
    "/lookups/customers",
    "/lookups/locations",
    "/lookups/departments",
)


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_viewers_cannot_write(
    client: TestClient, add_user: Callable[..., User], method: str, path: str, body: Any
) -> None:
    _sign_in(client, add_user, Role.VIEWER)
    url = path.format(id=uuid.uuid4())
    kwargs = {"json": body} if body is not None else {}
    assert client.request(method.upper(), url, **kwargs).status_code == 403


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_writes_need_a_session_and_the_csrf_header(
    app: Any, add_user: Callable[..., User], method: str, path: str, body: Any
) -> None:
    url = path.format(id=uuid.uuid4())
    kwargs = {"json": body} if body is not None else {}
    with TestClient(app) as anonymous:
        assert anonymous.request(method.upper(), url, **kwargs).status_code in (401, 403)
    with TestClient(app) as no_csrf:
        user = add_user()
        login = {"email": user.email, "password": PASSWORD}
        assert no_csrf.post("/auth/login", json=login, headers=CSRF_HEADERS).status_code == 204
        assert no_csrf.request(method.upper(), url, **kwargs).status_code == 403


def test_viewers_read_everything(
    client: TestClient,
    add_user: Callable[..., User],
    world: dict[str, uuid.UUID],
) -> None:
    with TestClient(client.app, headers=CSRF_HEADERS) as writer:
        _sign_in(writer, add_user, Role.ADMIN)
        order = _create(writer, _example(world))
    _sign_in(client, add_user, Role.VIEWER)
    for path in READS:
        assert client.get(path.format(id=order["id"])).status_code == 200, path
    contacts = client.get("/lookups/contacts", params={"customer_id": str(world["customer"])})
    assert contacts.status_code == 200
    pairs = client.get(EARLIER, params={"shipper_customer_id": str(world["customer"])})
    assert pairs.status_code == 200
    assert client.get("/orders").status_code == 200


def test_unknown_orders_are_404(client: TestClient, planner: User) -> None:
    missing = uuid.uuid4()
    assert client.get(f"/orders/{missing}").status_code == 404
    assert client.get(f"/orders/{missing}/history").status_code == 404
    assert client.delete(f"/orders/{missing}").status_code == 404
    assert client.post(f"/orders/{missing}/copy").status_code == 404
    stamp = {"expected_updated_at": "2026-12-12T10:00:00+00:00"}
    assert client.post(f"/orders/{missing}/confirm", json=stamp).status_code == 404


# --- the path of D130: draft, confirm, copy, cancel, delete, history


def test_the_demo_example_from_draft_to_cancel_with_history(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    assert draft["status"] == "draft" and draft["order_code"] is None
    assert draft["source"] == "manual"
    assert draft["metrics"]["ldm"] == "8.00"
    assert draft["metrics"]["chargeable_weight_kg"] == "14800.00"
    assert draft["metrics"]["quantity"] == 20
    assert draft["lines"][0]["ldm"] == "8.0"
    # DAP: the seller (shipper) pays, by the Incoterm (D130, D140)
    assert draft["payer_customer_id"] == str(world["customer"])
    assert draft["payer_source"] == "incoterm"
    assert (draft["incoterm_code"], draft["incoterm_place"]) == ("DAP", "Hamburg")
    assert (draft["incoterm_version"], draft["freight_terms"]) == ("2020", "prepaid")
    assert draft["actions"] == {
        "can_edit": True,
        "editable_fields": None,
        "can_confirm": True,
        "can_cancel": False,
        "can_delete": True,
        "can_copy": True,
        "can_move_department": False,
        "move_reason_required": False,
    }
    assert not [f for f in draft["findings"] if f["severity"] == "blocking"]

    confirmed = _confirm(client, draft)
    assert confirmed.status_code == 200, confirmed.text
    order = confirmed.json()
    assert (order["status"], order["order_code"]) == ("open", "FF-000001")
    assert order["confirmed_at"] is not None
    assert order["confirmed_by"] == str(planner.id)

    copy = client.post(f"/orders/{order['id']}/copy")
    assert copy.status_code == 201
    copied = copy.json()
    assert copied["status"] == "draft" and copied["order_code"] is None
    assert copied["copied_from"] == {"id": order["id"], "order_code": "FF-000001"}

    cancelled = client.post(
        f"/orders/{order['id']}/cancel",
        json={"expected_updated_at": order["updated_at"], "reason": "Demo: customer cancelled"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "Demo: customer cancelled"

    assert client.delete(f"/orders/{copied['id']}").status_code == 204
    assert client.get(f"/orders/{copied['id']}").status_code == 404

    groups = client.get(f"/orders/{order['id']}/history").json()["items"]
    # newest first: cancel, confirm, create
    assert [g["entries"][0]["action"] for g in groups] == ["update", "update", "create"]
    cancel_fields = {e["field"] for e in groups[0]["entries"]}
    assert {"status", "cancel_reason"} <= cancel_fields
    confirm_fields = {e["field"] for e in groups[1]["entries"]}
    assert {"status", "order_code", "confirmed_at", "confirmed_by", "confirmed_snapshot"} <= (
        confirm_fields
    )
    created = groups[2]["entries"]
    assert {e["entity_type"] for e in created} == {"order", "order_line"}
    assert all(g["changed_by_email"] == planner.email for g in groups)


def test_a_deleted_draft_leaves_its_deletion_marks(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    draft = _create(client, _example(world))
    assert client.delete(f"/orders/{draft['id']}").status_code == 204
    with test_engine.connect() as conn:
        actions = conn.execute(
            text("SELECT entity_type, action FROM audit_log WHERE entity_id IN (:o, :l)"),
            {"o": draft["id"], "l": draft["lines"][0]["id"]},
        ).all()
    assert sorted(actions) == [
        ("order", "create"),
        ("order", "delete"),
        ("order_line", "create"),
        ("order_line", "delete"),
    ]


def test_only_drafts_are_deleted(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    response = client.delete(f"/orders/{order['id']}")
    assert (response.status_code, response.json()["detail"]) == (409, "not_deletable")
    # an order split from a draft stops its deletion (D22)
    draft = _create(client, _example(world))
    _insert(
        test_engine,
        "orders",
        customer_id=world["customer"],
        split_from_order_id=uuid.UUID(draft["id"]),
    )
    response = client.delete(f"/orders/{draft['id']}")
    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "deletion_blocked", "blocks": ["split_orders"]}


# --- create


def test_a_draft_needs_only_the_orderer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, {"customer_id": str(world["customer"])})
    assert draft["status"] == "draft" and draft["lines"] == []
    assert draft["payer_customer_id"] == str(world["customer"])  # no terms: the orderer
    blocking = {f["code"] for f in draft["findings"] if f["severity"] == "blocking"}
    assert {"missing_load_type", "missing_pickup_location", "no_goods_lines"} <= blocking
    assert client.post("/orders", json={}).status_code == 422


def test_create_takes_the_customers_default_time_type(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    customer = _customer(test_engine, "Demo Fix Oy", default_delivery_time_type="FIX")
    draft = _create(client, {"customer_id": str(customer)})
    assert draft["delivery_time_type"] == "FIX"
    given = _create(client, {"customer_id": str(customer), "delivery_time_type": "ETA"})
    assert given["delivery_time_type"] == "ETA"


def test_a_contradiction_is_refused_with_its_findings_and_nothing_is_saved(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    body = _example(world, temperature={"temp_min_c": "8.0", "temp_max_c": "2.0"})
    body["pickup"] = {"earliest_date": "2026-12-15", "latest_date": "2026-12-14"}
    response = client.post("/orders", json=body)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation_failed"
    assert _codes(detail["findings"]) == {
        "pickup_latest_before_earliest",
        "temperature_min_above_max",
    }
    with test_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM orders")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM audit_log")).scalar() == 0


@pytest.mark.parametrize(
    ("changes", "code", "field"),
    [
        ({"customer_id": str(uuid.uuid4())}, "customer_invalid", "customer_id"),
        ({"consignee_customer_id": str(uuid.uuid4())}, "party_invalid", "consignee_customer_id"),
        ({"pickup_location_id": str(uuid.uuid4())}, "location_invalid", "pickup_location_id"),
        ({"contact_id": str(uuid.uuid4())}, "contact_invalid", "contact_id"),
        (
            {"dangerous_goods": [{"line_index": 3, "un_number": "1203"}]},
            "line_reference_invalid",
            "dangerous_goods[0]",
        ),
    ],
)
def test_invalid_references_are_422_with_a_code(
    client: TestClient,
    planner: User,
    world: dict[str, uuid.UUID],
    changes: dict[str, Any],
    code: str,
    field: str,
) -> None:
    response = client.post("/orders", json=_example(world, **changes))
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": code, "field": field}


def test_archived_rows_are_not_chosen_anew_but_stay_where_they_were(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    draft = _create(client, _example(world))
    other = _contact(test_engine, world["customer"])
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE locations SET archived_at = now() WHERE id = :id"), {"id": world["mill"]}
        )
        conn.execute(text("UPDATE contacts SET archived_at = now() WHERE id = :id"), {"id": other})
    # the archived mill stays on the draft
    assert _put(client, draft, note_internal="Demo note").status_code == 200
    response = client.post("/orders", json=_example(world))
    assert response.json()["detail"] == {"code": "location_invalid", "field": "pickup_location_id"}
    response = client.post("/orders", json=_example(world, contact_id=str(other)))
    assert response.status_code == 422


def test_the_detail_names_its_references_archived_ones_included(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    contact = _contact(test_engine, world["customer"])
    order = _create(client, _example(world, contact_id=str(contact)))
    names = order["names"]
    assert names["customer"] == {
        "id": str(world["customer"]),
        "name": "Demo Paper Oy",
        "archived": False,
        "po_required": False,
        "customer_reference_required": False,
        "own_company": False,
    }
    assert names["shipper"]["name"] == "Demo Paper Oy"
    assert names["consignee"]["name"] == "Demo Papier GmbH"
    assert names["contact"] == {"id": str(contact), "name": "Demo Contact", "archived": False}
    assert names["payer"]["id"] == order["payer_customer_id"]
    assert names["delivery_location"] == {
        "id": str(world["warehouse"]),
        "name": "Demo Papier Lager Site",
        "archived": False,
        "city": None,
        "country": "DE",
        "timezone": "Europe/Berlin",
        "booking_required": False,
        "requires_pickup_reference": False,
        "requires_delivery_reference": False,
    }
    # D72: an archived row keeps its name on the order, marked as archived
    with test_engine.begin() as conn:
        for table, row in (
            ("customers", world["consignee"]),
            ("locations", world["mill"]),
            ("contacts", contact),
        ):
            conn.execute(
                text(f"UPDATE {table} SET archived_at = now() WHERE id = :id"), {"id": row}
            )
    names = client.get(f"/orders/{order['id']}").json()["names"]
    assert names["consignee"] == {
        "id": str(world["consignee"]),
        "name": "Demo Papier GmbH",
        "archived": True,
        "po_required": False,
        "customer_reference_required": False,
        "own_company": False,
    }
    assert names["pickup_location"]["name"] == "Demo Paper Mill Site"
    assert names["pickup_location"]["archived"] is True
    assert names["contact"]["archived"] is True


def test_the_names_carry_the_flags_archived_rows_included(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """The form shows the payer's and places' flags as hints (D130, D138), also for archived
    rows (D72), without a lookup by name."""
    order = _create(client, _example(world))
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE customers SET po_required = true, customer_reference_required = true,"
                " archived_at = now() WHERE id = :id"
            ),
            {"id": uuid.UUID(order["payer_customer_id"])},
        )
        conn.execute(
            text(
                "UPDATE locations SET booking_required = true, requires_pickup_reference = true,"
                " archived_at = now() WHERE id = :id"
            ),
            {"id": world["mill"]},
        )
        conn.execute(
            text("UPDATE locations SET requires_delivery_reference = true WHERE id = :id"),
            {"id": world["warehouse"]},
        )
    names = client.get(f"/orders/{order['id']}").json()["names"]
    payer = names["payer"]
    assert (payer["archived"], payer["po_required"], payer["customer_reference_required"]) == (
        True,
        True,
        True,
    )
    pickup, delivery = names["pickup_location"], names["delivery_location"]
    assert pickup["archived"] is True
    assert (pickup["booking_required"], pickup["requires_pickup_reference"]) == (True, True)
    assert pickup["requires_delivery_reference"] is False
    assert delivery["requires_delivery_reference"] is True
    assert delivery["booking_required"] is False


def test_a_draft_without_references_names_only_the_customer_and_payer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    names = _create(client, {"customer_id": str(world["customer"])})["names"]
    assert names["customer"]["name"] == "Demo Paper Oy"
    assert names["payer"] == names["customer"]  # suggested by the order rule: the orderer (D140)
    assert names["department"]["name"] == "Yleisrahti, kansainvälinen"  # the orderer's (D141)
    known = ("customer", "payer", "department")
    assert {k: v for k, v in names.items() if k not in known} == {
        "contact": None,
        "payer_party": None,
        "shipper": None,
        "consignee": None,
        "pickup_location": None,
        "delivery_location": None,
    }


def test_a_contact_must_be_the_orderers(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    own = _contact(test_engine, world["customer"])
    foreign = _contact(test_engine, world["consignee"])
    assert _create(client, _example(world, contact_id=str(own)))["contact_id"] == str(own)
    response = client.post("/orders", json=_example(world, contact_id=str(foreign)))
    assert response.json()["detail"]["code"] == "contact_invalid"


def _contact(engine: Engine, customer: uuid.UUID) -> uuid.UUID:
    return _insert(engine, "contacts", customer_id=customer, name="Demo Contact", role="orders")


@pytest.mark.parametrize(
    "body",
    [
        {"note_internal": "x" * 4001},
        {"customer_reference": "x" * 101},
        {"customer_reference": "DEMO\x00REF"},
        {"lines": [{"quantity": 1}] * 201},
        {"declared_value": {"amount": "1.005", "currency": "EUR"}},
        {"min_internal_height_m": "3.005"},
        {"min_internal_height_m": "100"},
        {"unknown_field": 1},
    ],
)
def test_inputs_are_bounded(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], body: dict[str, Any]
) -> None:
    assert client.post("/orders", json=_example(world, **body)).status_code == 422


def test_the_minimum_internal_height_is_kept_as_given(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    """D139: the Mega choice's 3.00 m comes back as the decimal string it was sent as."""
    created = client.post("/orders", json=_example(world, min_internal_height_m="3.00"))
    assert created.status_code == 201
    assert created.json()["min_internal_height_m"] == "3.00"
    updated = _put(client, created.json(), min_internal_height_m=None)
    assert updated.status_code == 200
    assert updated.json()["min_internal_height_m"] is None


@pytest.mark.parametrize("height", ["0", "-3.00"])
def test_a_height_that_is_not_positive_is_a_finding_at_the_field(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], height: str
) -> None:
    response = client.post("/orders", json=_example(world, min_internal_height_m=height))
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation_failed"
    assert [(f["code"], f["path"]) for f in detail["findings"]] == [
        ("min_internal_height_not_positive", "min_internal_height_m")
    ]


def test_the_declared_value_is_cents_in_the_database(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _create(
        client, _example(world, declared_value={"amount": "125000.50", "currency": "EUR"})
    )
    assert order["declared_value"] == {"amount": "125000.50", "currency": "EUR"}
    with test_engine.connect() as conn:
        cents = conn.execute(
            text("SELECT declared_value_cents FROM orders WHERE id = :id"), {"id": order["id"]}
        ).scalar()
    assert cents == 12_500_050


# --- replace


def test_put_replaces_lines_dangerous_goods_and_temperature_and_logs_each_change(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    first = draft["lines"][0]
    body = _as_input(draft)
    body["lines"] = [
        {"description": "Demo extra cartons", "quantity": 5, "package_type": "box"},
        {**body["lines"][0], "quantity": 22},
    ]
    body["dangerous_goods"] = [{"line_index": 1, "un_number": "1263", "hazard_class": "3"}]
    body["temperature"] = {"temp_min_c": "2.0", "temp_max_c": "8.0"}
    response = client.put(f"/orders/{draft['id']}", json=body)
    assert response.status_code == 200, response.text
    order = response.json()
    assert [line["line_no"] for line in order["lines"]] == [1, 2]
    assert order["lines"][1]["id"] == first["id"]  # kept, renumbered
    assert order["lines"][1]["quantity"] == 22
    assert order["dangerous_goods"][0]["line_index"] == 1
    assert order["temperature"]["temp_max_c"] == "8.0"

    # remove the line the dangerous goods row is on and the temperature
    body = _as_input(order)
    body["lines"] = [body["lines"][0]]
    body["dangerous_goods"] = [{**order["dangerous_goods"][0], "line_index": None}]
    body["temperature"] = None
    response = client.put(f"/orders/{draft['id']}", json=body)
    assert response.status_code == 200, response.text
    assert len(response.json()["lines"]) == 1 and response.json()["temperature"] is None

    groups = client.get(f"/orders/{draft['id']}/history").json()["items"]
    latest = {(e["entity_type"], e["action"], e["field"]) for e in groups[0]["entries"]}
    assert ("order_line", "delete", None) in latest
    assert ("temperature_requirements", "delete", None) in latest
    assert ("dangerous_goods", "update", "order_line_id") in latest
    earlier = {(e["entity_type"], e["action"], e["field"]) for e in groups[1]["entries"]}
    assert ("order_line", "update", "quantity") in earlier
    assert ("order_line", "update", "line_no") in earlier
    assert ("order_line", "create", None) in earlier
    assert ("dangerous_goods", "create", None) in earlier
    assert ("temperature_requirements", "create", None) in earlier


def test_a_stale_save_is_409_and_an_unchanged_one_is_not_logged(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    assert _put(client, draft).status_code == 200  # nothing changed
    assert len(client.get(f"/orders/{draft['id']}/history").json()["items"]) == 1
    saved = _put(client, draft, note_internal="Demo first")
    assert saved.status_code == 200
    stale = _put(client, draft, note_internal="Demo second")
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale")
    again = _put(client, saved.json(), note_internal="Demo second")
    assert again.status_code == 200
    assert again.json()["updated_at"] != saved.json()["updated_at"]


def test_a_line_id_of_another_order_is_refused(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    one = _create(client, _example(world))
    other = _create(client, _example(world))
    body = _as_input(one)
    body["lines"] = [{**body["lines"][0], "id": other["lines"][0]["id"]}]
    response = client.put(f"/orders/{one['id']}", json=body)
    assert response.json()["detail"] == {"code": "line_reference_invalid", "field": "lines[0].id"}


def test_a_manual_payer_stays_and_a_suggested_one_follows_the_incoterm(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    fca = _put(client, draft, incoterm_code="FCA", incoterm_place="Tampere").json()
    assert fca["payer_customer_id"] == str(world["consignee"])
    assert (fca["payer_source"], fca["freight_terms"]) == ("incoterm", "collect")
    manual = _put(
        client, fca, payer_customer_id=str(world["customer"]), payer_source="manual"
    ).json()
    assert manual["payer_source"] == "manual"
    kept = _put(client, manual, incoterm_code="EXW").json()
    assert kept["payer_customer_id"] == str(world["customer"])
    assert kept["payer_source"] == "manual"


def test_a_manual_payer_override_is_logged(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    """D140: overriding the suggested payer is logged in the history (audit_log)."""
    order = _confirm(client, _create(client, _example(world))).json()
    assert order["payer_source"] == "incoterm"
    _put(client, order, payer_customer_id=str(world["consignee"]), payer_source="manual")
    entries = client.get(f"/orders/{order['id']}/history").json()["items"][0]["entries"]
    changes = {e["field"]: (e["old_value"], e["new_value"]) for e in entries}
    assert changes == {
        "payer_customer_id": (str(world["customer"]), str(world["consignee"])),
        "payer_source": ("incoterm", "manual"),
    }


@pytest.mark.parametrize(
    ("incoterm", "source", "payer", "freight_terms"),
    [
        ("EXW", "incoterm", "consignee", "collect"),
        ("FCA", "incoterm", "consignee", "collect"),
        ("CPT", "incoterm", "customer", "prepaid"),
        ("CIP", "incoterm", "customer", "prepaid"),
        ("DAP", "incoterm", "customer", "prepaid"),
        ("DPU", "incoterm", "customer", "prepaid"),
        ("DDP", "incoterm", "customer", "prepaid"),
        # no paying side: the orderer (here the shipper) is suggested, and the terms follow it
        ("FOB", "order_rule", "customer", "prepaid"),
        (None, "order_rule", "customer", "prepaid"),
    ],
)
def test_the_incoterm_gives_the_payer_and_the_freight_terms(
    client: TestClient,
    planner: User,
    world: dict[str, uuid.UUID],
    incoterm: str | None,
    source: str,
    payer: str,
    freight_terms: str | None,
) -> None:
    # the orderer is the shipper here; the consignee pays when the buyer pays
    order = _create(client, _example(world, incoterm_code=incoterm, incoterm_place=None))
    assert order["payer_customer_id"] == str(world[payer])
    assert (order["payer_source"], order["freight_terms"]) == (source, freight_terms)
    assert order["payer_suggestion"]["source"] == source
    assert order["payer_suggestion"]["incoterm"] == incoterm
    # an orderer that is the shipper needs no check (21.12.2026)
    assert "payer_orderer_check" not in _codes(order["findings"])


def test_a_third_party_orderer_without_an_incoterm_is_to_be_checked(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    forwarder = _customer(test_engine, "Demo Forwarder Oy")
    order = _create(
        client,
        _example(world, customer_id=str(forwarder), incoterm_code=None, incoterm_place=None),
    )
    assert order["payer_customer_id"] == str(forwarder)
    assert order["freight_terms"] == "third_party"
    finding = next(f for f in order["findings"] if f["code"] == "payer_orderer_check")
    assert finding["path"] == "payer_customer_id"


def test_a_third_party_orderer_is_checked_with_a_usable_incoterm_too(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """PR #69's open points (21.12.2026): the Incoterm's party is suggested, and checked."""
    forwarder = _customer(test_engine, "Demo Forwarder Oy")
    order = _create(client, _example(world, customer_id=str(forwarder), incoterm_code="DAP"))
    assert (order["payer_customer_id"], order["payer_source"]) == (
        str(world["customer"]),
        "incoterm",
    )
    assert order["freight_terms"] == "prepaid"
    finding = next(f for f in order["findings"] if f["code"] == "payer_orderer_check")
    assert (finding["path"], finding["detail"]) == ("payer_customer_id", None)
    # a payer chosen by hand is the dispatcher's decision: no check
    chosen = _put(client, order, payer_customer_id=str(forwarder), payer_source="manual").json()
    assert chosen["freight_terms"] == "third_party"
    assert "payer_orderer_check" not in _codes(chosen["findings"])


def test_with_a_party_missing_the_freight_terms_and_the_check_are_left_out(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """PR #69's open points (21.12.2026): the payer may be the missing party."""
    forwarder = _customer(test_engine, "Demo Forwarder Oy")
    order = _create(
        client,
        _example(
            world,
            customer_id=str(forwarder),
            consignee_customer_id=None,
            incoterm_code=None,
            incoterm_place=None,
        ),
    )
    assert (order["payer_customer_id"], order["freight_terms"]) == (str(forwarder), None)
    assert "payer_orderer_check" not in _codes(order["findings"])
    # a payer that is the party on the order still gives its terms
    chosen = _put(
        client, order, payer_customer_id=str(world["customer"]), payer_source="manual"
    ).json()
    assert chosen["freight_terms"] == "prepaid"


@pytest.mark.parametrize(
    ("payer", "freight_terms"),
    [("customer", "prepaid"), ("consignee", "collect"), ("other", "third_party")],
)
def test_the_freight_terms_follow_a_manual_payer_whatever_the_incoterm(
    client: TestClient,
    planner: User,
    world: dict[str, uuid.UUID],
    test_engine: Engine,
    payer: str,
    freight_terms: str,
) -> None:
    """D140 (21.12.2026): e.g. FCA (the buyer pays) with the shipper chosen by hand: prepaid."""
    ids = {**world, "other": _customer(test_engine, "Demo Group Oy")}
    order = _create(client, _example(world, incoterm_code="FCA"))
    assert order["freight_terms"] == "collect"
    chosen = _put(client, order, payer_customer_id=str(ids[payer]), payer_source="manual").json()
    assert (chosen["payer_source"], chosen["freight_terms"]) == ("manual", freight_terms)


def test_an_archived_payer_is_a_warning_suggested_or_manual(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """D140 (21.12.2026, PR #69's open points): the payer has no active customer card."""
    order = _create(client, _example(world, incoterm_code="FCA"))
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE customers SET archived_at = now() WHERE id = :id"),
            {"id": world["consignee"]},
        )
    order = client.get(f"/orders/{order['id']}").json()
    finding = next(f for f in order["findings"] if f["code"] == "payer_customer_inactive")
    assert (finding["severity"], finding["path"], finding["detail"]) == (
        "warning",
        "payer_customer_id",
        "archived",
    )
    chosen = _put(
        client, order, payer_customer_id=str(world["consignee"]), payer_source="manual"
    ).json()
    codes = [f["code"] for f in chosen["findings"]]
    assert codes.count("payer_customer_inactive") == 1


def test_an_order_without_goods_or_an_internal_one_has_no_freight_terms(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """Freight terms belong to a goods carriage for an outside customer (D140, 21.12.2026)."""
    washing = _create(client, {"customer_id": str(world["customer"]), "order_type": "washing"})
    assert (washing["payer_customer_id"], washing["freight_terms"]) == (
        str(world["customer"]),
        None,
    )
    own = _customer(test_engine, "Demo Own Freight Oy", type="own_company")
    internal = _create(client, _example(world, customer_id=str(own)))
    assert (internal["payer_customer_id"], internal["freight_terms"]) == (str(own), None)
    # the form predicts the terms from the same flag the server reads (P6)
    assert internal["names"]["customer"]["own_company"] is True
    assert washing["names"]["customer"]["own_company"] is False


def test_the_orderers_credit_hold_reads_as_the_payers_when_it_pays(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """The credit risk is the payer's: the orderer that pays has a payer's hold (D140)."""
    _hold(test_engine, None, customer_id=world["customer"], source="system")
    order = _create(client, _example(world))  # DAP: the orderer (the shipper) pays
    holds = [f["detail"] for f in order["findings"] if f["code"] == "customer_hold_active"]
    assert holds == ["payer:credit"]


def test_a_payers_credit_hold_names_the_role_and_is_said_once(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """D140 (21.12.2026): the hold shows as `customer_hold_active` with the payer's role, not
    again as an inactive customer."""
    _hold(test_engine, None, customer_id=world["consignee"], source="system")
    order = _create(client, _example(world, incoterm_code="FCA"))
    holds = [f for f in order["findings"] if f["code"] == "customer_hold_active"]
    assert [f["detail"] for f in holds] == ["payer:credit"]
    assert "payer_customer_inactive" not in _codes(order["findings"])


def test_an_incoterm_without_its_party_needs_a_manual_payer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    """D140: DAP without a shipper gives no suggestion; the payer must be chosen by hand."""
    order = _create(client, _example(world, shipper_customer_id=None))
    assert order["payer_customer_id"] is None
    assert order["payer_suggestion"]["customer_id"] is None
    finding = next(f for f in order["findings"] if f["code"] == "payer_manual_required")
    assert (finding["path"], finding["detail"]) == ("payer_customer_id", "DAP:shipper")
    chosen = _put(
        client, order, payer_customer_id=str(world["consignee"]), payer_source="manual"
    ).json()
    assert chosen["payer_customer_id"] == str(world["consignee"])
    assert "payer_manual_required" not in _codes(chosen["findings"])


def test_a_place_needs_an_incoterm(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    response = client.post(
        "/orders", json=_example(world, incoterm_code=None, incoterm_place="Hamburg")
    )
    assert response.status_code == 422
    assert "incoterm_place_without_code" in _codes(response.json()["detail"]["findings"])


def test_a_confirmed_order_keeps_its_required_values(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    response = _put(client, order, pickup_location_id=None)
    assert response.status_code == 422
    assert "missing_pickup_location" in _codes(response.json()["detail"]["findings"])
    # the delivery window may move on a confirmed order (D82), and it is logged
    moved = _put(
        client,
        order,
        delivery={**order["delivery"], "latest_time": "15:00:00"},
    )
    assert moved.status_code == 200, moved.text
    entries = client.get(f"/orders/{order['id']}/history").json()["items"][0]["entries"]
    assert [(e["field"], e["new_value"]) for e in entries] == [("delivery_latest_time", "15:00:00")]


def _set_status(engine: Engine, order_id: str, status: str, **extra: Any) -> None:
    sets = ", ".join(["status = :status", *(f"{k} = :{k}" for k in extra)])
    with engine.begin() as conn:
        conn.execute(
            text(f"UPDATE orders SET {sets} WHERE id = :id"),
            {"id": order_id, "status": status, **extra},
        )


@pytest.mark.parametrize("status", ["routed", "planned", "in_transit"])
def test_orders_until_delivered_are_fully_editable(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine, status: str
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], status)
    order = client.get(f"/orders/{order['id']}").json()
    assert order["actions"]["can_edit"] and order["actions"]["editable_fields"] is None
    response = _put(client, order, pickup_reference="DEMO-LOAD-1", load_type="FTL")
    assert response.status_code == 200, response.text


_DELIVERED_ALLOWED = [
    "customer_reference",
    "delivery_reference",
    "lines.declared_ldm",
    "lines.weight_kg",
    "note_carrier",
    "note_freight_exchange",
    "note_internal",
    "payer_customer_id",
    "payer_source",
    "pickup_reference",
    "po_number",
]


def test_a_delivered_order_changes_only_its_references_notes_payer_weight_and_ldm(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], "delivered")
    order = client.get(f"/orders/{order['id']}").json()
    assert order["actions"]["editable_fields"] == _DELIVERED_ALLOWED
    ok = _put(
        client,
        order,
        pickup_reference="DEMO-LOAD-1",
        delivery_reference="DEMO-UNLOAD-1",
        po_number="DEMO-PO-1",
        note_carrier="Demo note",
    )
    assert ok.status_code == 200, ok.text
    refused = _put(client, ok.json(), load_type="FTL", note_internal="Demo")
    assert refused.status_code == 409
    assert refused.json()["detail"] == {
        "code": "not_editable",
        "fields": ["load_type"],
        "allowed_fields": _DELIVERED_ALLOWED,
    }
    lines = _as_input(ok.json())["lines"]
    # the delivered quantity is no order field (events and POD, rule 9)
    refused = _put(client, ok.json(), lines=[{**lines[0], "quantity": 21}])
    assert refused.json()["detail"]["fields"] == ["lines.quantity"]
    # adding or removing lines is refused as a whole
    refused = _put(client, ok.json(), lines=[*lines, {**lines[0], "id": None}])
    assert refused.json()["detail"]["fields"] == ["lines"]
    refused = _put(client, ok.json(), temperature={"temp_min_c": "2", "temp_max_c": "8"})
    assert refused.json()["detail"]["fields"] == ["temperature"]


def test_a_delivered_order_corrects_its_weight_ldm_and_payer_with_history(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], "delivered")
    order = client.get(f"/orders/{order['id']}").json()
    lines = _as_input(order)["lines"]
    corrected = _put(
        client,
        order,
        lines=[{**lines[0], "weight_kg": "5400", "declared_ldm": "8.4"}],
        payer_customer_id=str(world["consignee"]),
        payer_source="manual",
    )
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["status"] == "delivered"
    assert body["payer_customer_id"] == str(world["consignee"])
    assert body["metrics"]["actual_weight_kg"] == "5400.00"
    assert body["metrics"]["ldm"] == "8.40"
    entries = client.get(f"/orders/{order['id']}/history").json()["items"][0]["entries"]
    changed = {(e["entity_type"], e["field"], e["new_value"]) for e in entries}
    assert {
        ("order", "payer_customer_id", str(world["consignee"])),
        ("order", "payer_source", "manual"),
        ("order_line", "weight_kg", "5400"),
        ("order_line", "declared_ldm", "8.4"),
    } <= changed


def test_a_new_payer_on_a_delivered_order_brings_its_po_requirement(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], "delivered")
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE customers SET po_required = true WHERE id = :id"),
            {"id": world["consignee"]},
        )
    order = client.get(f"/orders/{order['id']}").json()
    change = {"payer_customer_id": str(world["consignee"]), "payer_source": "manual"}
    refused = _put(client, order, **change)
    assert refused.status_code == 422
    assert "missing_po_number" in _codes(refused.json()["detail"]["findings"])
    assert _put(client, order, po_number="DEMO-PO-7", **change).status_code == 200


@pytest.mark.parametrize(
    ("status", "extra"),
    [("invoiced", {}), ("cancelled", {"cancel_reason": "Demo"})],
)
def test_closed_orders_are_not_edited(
    client: TestClient,
    planner: User,
    world: dict[str, uuid.UUID],
    test_engine: Engine,
    status: str,
    extra: dict[str, Any],
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], status, **extra)
    order = client.get(f"/orders/{order['id']}").json()
    assert order["actions"]["can_edit"] is False
    response = _put(client, order, note_internal="Demo")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_editable"
    assert response.json()["detail"]["allowed_fields"] == []


def test_a_rejected_order_is_not_edited(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _create(client, _example(world))
    _set_status(test_engine, order["id"], "rejected", reject_reason="Demo")
    order = client.get(f"/orders/{order['id']}").json()
    assert _put(client, order, note_internal="Demo").status_code == 409


# --- confirm


def test_confirmation_with_blocking_findings_is_422_and_takes_no_code(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, {"customer_id": str(world["customer"])})
    response = _confirm(client, draft)
    assert response.status_code == 422
    assert "missing_load_type" in _codes(response.json()["detail"]["findings"])
    order = _confirm(client, _create(client, _example(world))).json()
    assert order["order_code"] == "FF-000001"  # the refusal left no gap


def test_confirm_twice_is_409_and_needs_the_current_version(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    order = _confirm(client, draft).json()
    assert _confirm(client, draft).json()["detail"] == "stale"
    again = _confirm(client, order)
    assert again.status_code == 409
    assert again.json()["detail"] == {
        "code": "forbidden_transition",
        "current": "open",
        "target": "open",
    }
    second = _confirm(client, _create(client, _example(world))).json()
    assert second["order_code"] == "FF-000002"


def test_the_confirmation_snapshot_keeps_the_agreed_values(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    with test_engine.connect() as conn:
        snapshot = conn.execute(
            text("SELECT confirmed_snapshot FROM orders WHERE id = :id"), {"id": order["id"]}
        ).scalar_one()
    assert snapshot["delivery_latest_time"] == "14:00:00"
    assert snapshot["pickup_location_id"] == str(world["mill"])


def test_the_confirmation_snapshot_holds_the_parties_goods_and_load_totals(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    body = _example(
        world,
        goods_category="food",
        declared_value={"amount": "125000.50", "currency": "EUR"},
        po_number="DEMO-PO-1",
        pickup_reference="DEMO-LOAD-1",
        note_internal="Demo note",
        temperature={"temp_min_c": "2.0", "temp_max_c": "8.0"},
    )
    order = _confirm(client, _create(client, body))
    assert order.status_code == 200, order.text
    with test_engine.connect() as conn:
        snapshot = conn.execute(
            text("SELECT confirmed_snapshot FROM orders WHERE id = :id"),
            {"id": order.json()["id"]},
        ).scalar_one()
    from domain.orders import (
        CONFIRMED_SNAPSHOT_DERIVED_FIELDS,
        CONFIRMED_SNAPSHOT_FIELDS,
        CONFIRMED_SNAPSHOT_TEMPERATURE_FIELDS,
    )

    # JSONB keeps no key order: compare the keys as a set
    assert set(snapshot) == {
        *CONFIRMED_SNAPSHOT_FIELDS,
        *CONFIRMED_SNAPSHOT_TEMPERATURE_FIELDS,
        *CONFIRMED_SNAPSHOT_DERIVED_FIELDS,
    }
    assert snapshot["order_type"] == "goods"
    assert snapshot["customer_id"] == str(world["customer"])
    assert snapshot["shipper_customer_id"] == str(world["customer"])
    assert snapshot["consignee_customer_id"] == str(world["consignee"])
    assert snapshot["goods_category"] == "food"
    assert (snapshot["incoterm_code"], snapshot["incoterm_place"]) == ("DAP", "Hamburg")
    assert snapshot["declared_value_cents"] == 12500050
    assert snapshot["declared_value_currency"] == "EUR"
    assert snapshot["temp_min_c"] == "2.0"
    assert snapshot["temp_max_c"] == "8.0"
    assert snapshot["has_dg"] is False
    # 20 EUR pallets, 5 000 kg: 8.0 LDM, chargeable 8 x 1 850 = 14 800 kg
    assert snapshot["total_quantity"] == 20
    assert snapshot["actual_weight_kg"] == "5000.00"
    assert snapshot["ldm"] == "8.00"
    assert snapshot["pallet_places"] == 20
    assert snapshot["chargeable_weight_kg"] == "14800.00"
    assert snapshot["volume_m3"] is None
    # no references, PO or notes
    assert not {"po_number", "pickup_reference", "customer_reference", "note_internal"} & set(
        snapshot
    )


def test_the_confirmation_snapshot_marks_dangerous_goods(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    body = _example(
        world,
        dangerous_goods=[
            {
                "line_index": 0,
                "un_number": "1263",
                "proper_shipping_name": "PAINT",
                "hazard_class": "3",
                "packing_group": "III",
                "package_count": 4,
                "package_type": "drum",
                "quantity": "800",
                "quantity_unit": "l",
                "transport_category": 3,
                "tunnel_code": "D/E",
            }
        ],
    )
    order = _confirm(client, _create(client, body))
    assert order.status_code == 200, order.text
    with test_engine.connect() as conn:
        snapshot = conn.execute(
            text("SELECT confirmed_snapshot FROM orders WHERE id = :id"),
            {"id": order.json()["id"]},
        ).scalar_one()
    assert snapshot["has_dg"] is True
    assert snapshot["temp_min_c"] is None


# --- references (D138)


def test_reference_findings_follow_the_flags(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    draft = _create(client, _example(world, customer_reference=None))
    assert not {"pickup_reference_missing", "customer_reference_missing"} & _codes(
        draft["findings"]
    )
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE locations SET requires_pickup_reference = true,"
                " requires_delivery_reference = true"
            )
        )
        conn.execute(text("UPDATE customers SET customer_reference_required = true"))
    order = client.get(f"/orders/{draft['id']}").json()
    warnings = {f["code"]: f for f in order["findings"] if f["severity"] == "warning"}
    assert warnings["pickup_reference_missing"]["path"] == "pickup_reference"
    assert warnings["customer_reference_missing"]["path"] == "customer_reference"
    # the unloading reference usually comes after loading: no finding at confirmation
    assert not any("delivery_reference" in (f["path"] or "") for f in order["findings"])
    # a missing reference never stops the confirmation
    confirmed = _confirm(client, order)
    assert confirmed.status_code == 200
    given = _put(
        client,
        confirmed.json(),
        pickup_reference="DEMO-LOAD-1",
        customer_reference="DEMO-REF-9",
    ).json()
    assert not {"pickup_reference_missing", "customer_reference_missing"} & _codes(
        given["findings"]
    )


def test_reference_and_po_flags_are_read_from_the_payer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """D138: the requirement is the invoice approver's: the payer's, else the orderer's."""
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE customers SET customer_reference_required = true, po_required = true"
                " WHERE id = :id"
            ),
            {"id": world["consignee"]},
        )
    draft = _create(client, _example(world, customer_reference=None))
    # DAP: the orderer (the seller) pays, and the orderer has no requirements
    assert draft["payer_customer_id"] == str(world["customer"])
    assert not {"customer_reference_missing", "missing_po_number"} & _codes(draft["findings"])
    # the consignee pays: its requirements apply
    switched = _put(
        client, draft, payer_customer_id=str(world["consignee"]), payer_source="manual"
    ).json()
    assert {"customer_reference_missing", "missing_po_number"} <= _codes(switched["findings"])
    # suggested by FCA (the buyer pays) to the consignee as well
    collect = _put(
        client, switched, payer_customer_id=None, payer_source="order_rule", incoterm_code="FCA"
    ).json()
    assert collect["payer_customer_id"] == str(world["consignee"])
    assert {"customer_reference_missing", "missing_po_number"} <= _codes(collect["findings"])
    # back to the orderer: the requirements go away
    back = _put(
        client, collect, payer_customer_id=str(world["customer"]), payer_source="manual"
    ).json()
    assert not {"customer_reference_missing", "missing_po_number"} & _codes(back["findings"])


def test_references_are_trimmed(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    created = _create(
        client,
        _example(
            world,
            customer_reference="  DEMO-REF-1 ",
            po_number=" DEMO-PO-1",
            pickup_reference="DEMO-LOAD-1  ",
            delivery_reference="\tDEMO-UNLOAD-1",
        ),
    )
    assert created["customer_reference"] == "DEMO-REF-1"
    assert created["po_number"] == "DEMO-PO-1"
    assert created["pickup_reference"] == "DEMO-LOAD-1"
    assert created["delivery_reference"] == "DEMO-UNLOAD-1"


def test_blank_references_are_refused(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    response = client.post("/orders", json=_example(world, pickup_reference="  "))
    assert response.status_code == 422
    assert response.json()["detail"]["findings"] == [
        {"code": "text_blank", "severity": "blocking", "path": "pickup_reference", "detail": None}
    ]


# --- copy


def test_a_copy_is_a_new_draft_without_the_shipments_own_values(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    body = _example(
        world,
        po_number="DEMO-PO-1",
        pickup_reference="DEMO-LOAD-1",
        delivery_reference="DEMO-UNLOAD-1",
        note_internal="Demo note",
        dangerous_goods=[
            {
                "line_index": 0,
                "un_number": "1263",
                "proper_shipping_name": "PAINT",
                "hazard_class": "3",
                "packing_group": "III",
                "package_count": 4,
                "package_type": "drum",
                "quantity": "800",
                "quantity_unit": "l",
                "transport_category": 3,
                "tunnel_code": "(D/E)",
            }
        ],
        temperature={"temp_min_c": "2.0"},
    )
    order = _confirm(client, _create(client, body)).json()
    order = client.post(
        f"/orders/{order['id']}/cancel",
        json={"expected_updated_at": order["updated_at"], "reason": "Demo"},
    ).json()
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO holds (order_id, hold_type, category, reason, source)"
                " VALUES (:o, 'planning', 'documents', 'Demo', 'system')"
            ),
            {"o": order["id"]},
        )
    copied = client.post(f"/orders/{order['id']}/copy").json()
    assert copied["status"] == "draft"
    for name in (
        "customer_reference",
        "po_number",
        "pickup_reference",
        "delivery_reference",
        "cancel_reason",
        "confirmed_at",
    ):
        assert copied[name] is None, name
    assert copied["pickup"] == {
        "earliest_date": None,
        "earliest_time": None,
        "latest_date": None,
        "latest_time": None,
    }
    assert copied["note_internal"] == "Demo note"
    assert copied["load_type"] == "PTL"
    assert len(copied["lines"]) == 1 and copied["lines"][0]["id"] != order["lines"][0]["id"]
    assert copied["dangerous_goods"][0]["line_index"] == 0
    assert copied["temperature"]["temp_min_c"] == "2.0"
    assert copied["holds"] == []  # holds are not copied


def test_a_copy_takes_the_days_times_and_reference_it_is_given(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    # the source's delivery window is two days long
    source = _create(
        client,
        _example(
            world,
            delivery={
                "earliest_date": "2026-12-17",
                "earliest_time": "08:00:00",
                "latest_date": "2026-12-18",
                "latest_time": "14:00:00",
            },
        ),
    )
    url = f"/orders/{source['id']}/copy"
    given = {
        "pickup": {"date": "2026-12-28"},
        "delivery": {"date": "2026-12-30", "latest_time": "14:00:00"},
        "customer_reference": " DEMO-REF-2002 ",
    }
    response = client.post(url, json=given)
    assert response.status_code == 201, response.text
    copied = response.json()
    assert copied["status"] == "draft" and copied["copied_from"]["id"] == source["id"]
    assert copied["customer_reference"] == "DEMO-REF-2002"
    assert copied["pickup"] == {
        "earliest_date": "2026-12-28",
        "earliest_time": None,
        "latest_date": "2026-12-28",
        "latest_time": None,
    }
    assert copied["delivery"] == {
        "earliest_date": "2026-12-30",
        "earliest_time": None,
        "latest_date": "2026-12-30",
        "latest_time": "14:00:00",
    }
    # everything may be left out
    assert client.post(url, json={}).json()["pickup"]["earliest_date"] is None


def test_a_termin_copy_with_a_day_needs_the_clock_time(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    source = _create(client, _example(world))
    url = f"/orders/{source['id']}/copy"
    refused = client.post(url, json={"delivery": {"date": "2026-12-30"}})
    assert refused.status_code == 422
    assert _codes(refused.json()["detail"]["findings"]) == {"termin_needs_clock_time"}
    assert client.get("/orders").json()["total"] == 1  # nothing was saved
    # only a pickup day needs no time, and a time without its day is an input error
    assert client.post(url, json={"pickup": {"date": "2026-12-28"}}).status_code == 201
    no_day = client.post(url, json={"delivery": {"latest_time": "14:00:00"}})
    assert no_day.status_code == 422
    unknown = client.post(url, json={"po_number": "DEMO-PO-1"})
    assert unknown.status_code == 422


@pytest.mark.parametrize(
    ("day", "clock"),
    [("2026-12-30", "06:00:00+05:00"), ("0001-01-01", "06:00:00"), ("9999-12-31", "06:00:00")],
)
def test_a_window_is_a_plain_local_day_and_time(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], day: str, clock: str
) -> None:
    source = _create(client, _example(world))
    copy = {"delivery": {"date": day, "latest_time": clock}}
    assert client.post(f"/orders/{source['id']}/copy", json=copy).status_code == 422
    window = {"earliest_date": day, "latest_date": day, "latest_time": clock}
    assert client.post("/orders", json=_example(world, delivery=window)).status_code == 422


# --- confirming with the warnings that were shown (D138)


def _shown(order: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"code": f["code"], "path": f["path"], "detail": f["detail"]} for f in order["findings"]
    ]


def test_a_confirmation_accepts_only_the_warnings_shown(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _create(client, _example(world))
    assert order["findings"] == []
    # someone sets a hold on the customer after the order was read
    _hold(test_engine, None, customer_id=world["customer"], source="system")
    url = f"/orders/{order['id']}/confirm"
    body = {"expected_updated_at": order["updated_at"], "shown_warnings": _shown(order)}
    refused = client.post(url, json=body)
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "new_warnings"
    assert _codes(detail["findings"]) == {"customer_hold_active"}
    assert client.get(f"/orders/{order['id']}").json()["status"] == "draft"

    confirmed = client.post(url, json=body | {"shown_warnings": _shown(detail)})
    assert confirmed.status_code == 200, confirmed.text
    # the refused confirmation took no order code
    assert confirmed.json()["order_code"] == "FF-000001"


def test_shown_warnings_do_not_pass_a_blocking_finding(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    order = _create(client, _example(world, load_type=None))
    refused = client.post(
        f"/orders/{order['id']}/confirm",
        json={"expected_updated_at": order["updated_at"], "shown_warnings": _shown(order)},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "validation_failed"


# --- holds and duplicates


def test_holds_and_a_duplicate_reference_are_warnings(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    _hold(test_engine, None, customer_id=world["customer"], source="system")
    first = _confirm(client, _create(client, _example(world))).json()
    assert first["holds"][0]["origin"] == "customer_as_orderer"
    second = _create(client, _example(world))
    assert {"customer_hold_active", "duplicate_open_order"} <= _codes(second["findings"])
    listed = client.get("/orders").json()["items"]
    assert all(item["has_active_hold"] for item in listed)


def test_a_trips_hold_shows_on_the_order_and_in_the_list(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    trip = _insert(test_engine, "trips", status="draft")
    node = _insert(test_engine, "nodes", node_type="loading")
    _insert(
        test_engine,
        "order_nodes",
        order_id=order["id"],
        node_id=node,
        trip_id=trip,
        action="load",
        sequence=1,
    )
    _hold(test_engine, None, trip_id=trip, source="system", category="customs")
    read = client.get(f"/orders/{order['id']}").json()
    assert [(h["origin"], h["category"]) for h in read["holds"]] == [("trip", "customs")]
    assert "customer_hold_active" not in _codes(read["findings"])
    assert client.get("/orders").json()["items"][0]["has_active_hold"]


def test_the_tail_lift_at_each_end_and_the_notice(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    created = _create(client, _example(world, delivery_tail_lift=True))
    assert (created["pickup_tail_lift"], created["delivery_tail_lift"]) == (False, True)
    assert created["delivery_notice_required"] is False
    changes = {"pickup_tail_lift": True, "delivery_notice_required": True}
    saved = _put(client, created, **changes).json()
    assert saved["pickup_tail_lift"] and saved["delivery_notice_required"]
    refused = _put(client, saved, tail_lift=True)  # the old single field is gone
    assert refused.status_code == 422


# --- list


def test_the_list_filters_and_sums(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    other = _customer(test_engine, "Demo Other Oy")
    open_order = _confirm(client, _create(client, _example(world))).json()
    draft = _create(
        client,
        _example(
            world,
            customer_reference="DEMO-REF-2",
            pickup_reference="DEMO-LOAD-77",
            load_type="FTL",
            pickup={"earliest_date": "2026-12-20", "latest_date": "2026-12-20"},
            temperature={"temp_max_c": "6.0"},
        ),
    )
    cancelled = _confirm(client, _create(client, _example(world, customer_reference="X"))).json()
    client.post(
        f"/orders/{cancelled['id']}/cancel",
        json={"expected_updated_at": cancelled["updated_at"], "reason": "Demo"},
    )
    _create(client, {"customer_id": str(other)})

    def ids(**params: Any) -> list[str]:
        response = client.get("/orders", params=params)
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    assert cancelled["id"] not in ids()  # closed states hidden
    assert cancelled["id"] in ids(include_closed=True)
    assert ids(status=["cancelled"]) == [cancelled["id"]]
    assert set(ids(status=["draft", "open"], customer_id=str(world["customer"]))) == {
        open_order["id"],
        draft["id"],
    }
    assert ids(load_type="FTL") == [draft["id"]]
    assert ids(pickup_from="2026-12-16", pickup_to="2026-12-21") == [draft["id"]]
    assert ids(search="load-77") == [draft["id"]]
    assert ids(search="FF-000001") == [open_order["id"]]
    assert len(ids(search="demo other")) == 1

    item = client.get("/orders", params={"search": "FF-000001"}).json()["items"][0]
    assert item["quantity"] == 20 and item["ldm"] == "8.00"
    assert item["chargeable_weight_kg"] == "14800.00"
    assert item["pickup"]["name"] == "Demo Paper Mill Site"
    assert item["has_dangerous_goods"] is False and item["has_temperature"] is False
    assert client.get("/orders", params={"search": "load-77"}).json()["items"][0]["has_temperature"]
    page = client.get("/orders", params={"limit": 1}).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get("/orders", params={"limit": 201}).status_code == 422


def test_a_search_covers_closed_orders_after_the_open_ones(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    def order(reference: str, day: str, *, cancel: bool = False) -> str:
        window = {"earliest_date": day, "latest_date": day}
        body = _example(world, customer_reference=reference, pickup=window)
        created = _confirm(client, _create(client, body)).json()
        if cancel:
            client.post(
                f"/orders/{created['id']}/cancel",
                json={"expected_updated_at": created["updated_at"], "reason": "Demo"},
            )
        return str(created["id"])

    closed_exact = order("KRAFT", "2026-12-01", cancel=True)
    closed_old = order("KRAFT-OLD", "2026-12-02", cancel=True)
    closed_new = order("KRAFT-NEW", "2026-12-03", cancel=True)
    inside = order("AKRAFT", "2026-12-04")
    word = order("DEMO KRAFT 1", "2026-12-05")
    start = order("KRAFT-1", "2026-12-06")
    exact = order("kraft", "2026-12-07")

    def ids(**params: Any) -> list[str]:
        return [i["id"] for i in client.get("/orders", params=params).json()["items"]]

    found = [exact, start, word, inside, closed_exact, closed_new, closed_old]
    assert ids(search="kraft") == found
    # a chosen status still limits the search, and without a search closed orders stay hidden
    assert ids(search="kraft", status=["cancelled"]) == found[4:]
    assert ids() == [inside, word, start, exact]
    page = client.get("/orders", params={"search": "kraft", "limit": 2, "offset": 3}).json()
    assert page["total"] == 7 and [i["id"] for i in page["items"]] == found[3:5]


def test_delivered_orders_come_between_the_open_and_the_closed_in_a_search(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    def order(reference: str, day: str, state: str | None = None) -> str:
        window = {"earliest_date": day, "latest_date": day}
        body = _example(world, customer_reference=reference, pickup=window)
        created = _confirm(client, _create(client, body)).json()
        if state:
            with test_engine.begin() as connection:
                connection.execute(
                    text("UPDATE orders SET status = :s WHERE id = :id"),
                    {"s": state, "id": created["id"]},
                )
        return str(created["id"])

    invoiced = order("KRAFT", "2026-12-01", "invoiced")
    delivered_new = order("KRAFT-2", "2026-12-03", "delivered")
    delivered_old = order("KRAFT-1", "2026-12-02", "delivered")
    delivered_exact = order("KRAFT", "2026-12-04", "delivered")
    waiting = order("AKRAFT", "2026-12-14")
    page = client.get("/orders", params={"search": "kraft"}).json()
    assert [i["id"] for i in page["items"]] == [
        waiting,
        delivered_exact,
        delivered_old,
        delivered_new,
        invoiced,
    ]


def test_a_search_tells_what_it_found_when_the_row_does_not_show_it(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    body = _example(
        world,
        customer_reference="AB-77",
        po_number="PO 77-1",
        pickup_reference="77",
        delivery_reference="DEMO_9",
    )
    draft = _create(client, body)

    def match(search: str) -> Any:
        items = client.get("/orders", params={"search": search}).json()["items"]
        assert len(items) == 1
        return items[0]["match"]

    # the best match, not the first field; as written, not as searched
    assert match("77") == {"field": "pickup_reference", "value": "77"}
    assert match("77-") == {"field": "po_number", "value": "PO 77-1"}
    assert match("ab-77") == {"field": "customer_reference", "value": "AB-77"}
    assert match("o_9") == {"field": "delivery_reference", "value": "DEMO_9"}
    assert match("papier") == {"field": "consignee_customer_id", "value": "Demo Papier GmbH"}
    # the orderer's name is on the row, also when it is the shipper too
    assert match("demo") is None and match("paper") is None
    items = client.get("/orders").json()["items"]
    assert [i["match"] for i in items] == [None]
    # nor is the reference repeated when the order code matches as well
    _put(client, draft, customer_reference="REF-000001", po_number=None)
    assert match("000001") == {"field": "customer_reference", "value": "REF-000001"}
    _confirm(client, client.get(f"/orders/{draft['id']}").json())
    assert match("000001") is None


def test_a_search_names_a_shipper_that_is_not_the_orderer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    orderer = _customer(test_engine, "Demo Forwarding Oy")
    _create(client, _example(world, customer_id=str(orderer)))
    items = client.get("/orders", params={"search": "demo paper"}).json()["items"]
    assert items[0]["match"] == {"field": "shipper_customer_id", "value": "Demo Paper Oy"}


def test_a_past_pickup_day_warns_only_before_the_confirmation(
    client: TestClient,
    planner: User,
    world: dict[str, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def warned(order: dict[str, Any]) -> bool:
        return "pickup_in_past" in {f["code"] for f in order["findings"]}

    draft = _create(client, _example(world))
    other = _create(client, _example(world, customer_reference="DEMO-REF-1002"))
    assert not warned(draft)
    shown = [
        {"code": f["code"], "path": f["path"], "detail": f["detail"]} for f in draft["findings"]
    ]
    confirmed = _confirm(client, other).json()

    # midnight passes in Helsinki after the draft was opened (22:00 UTC)
    monkeypatch.setattr("app.orders.router._now", lambda: datetime(2026, 12, 15, 22, 1, tzinfo=UTC))
    body = {"expected_updated_at": draft["updated_at"], "shown_warnings": shown}
    refused = client.post(f"/orders/{draft['id']}/confirm", json=body)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "new_warnings"
    current = client.get(f"/orders/{draft['id']}").json()
    assert warned(current)
    accepted = _confirm(client, current)
    assert accepted.status_code == 200 and not warned(accepted.json())
    assert not warned(client.get(f"/orders/{confirmed['id']}").json())


def test_a_search_finds_the_shipper_and_the_consignee(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    orderer = _customer(test_engine, "Demo Forwarding Oy")
    order = _create(client, _example(world, customer_id=str(orderer)))
    _create(client, {"customer_id": str(orderer)})  # no parties at all
    for name in ("demo paper", "papier gmbh"):
        page = client.get("/orders", params={"search": name}).json()
        assert [i["id"] for i in page["items"]] == [order["id"]] and page["total"] == 1
    assert client.get("/orders", params={"search": "forwarding"}).json()["total"] == 2


# --- lookups


def test_customers_are_found_by_name_city_postal_code_and_business_id(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    for name, more in (
        ("Demo Aho Oy", {"city": "Kotka", "postal_code": "48100", "business_id": "1234567-1"}),
        ("Demo Kotka Oy", {}),
        ("Kotkan Demo Oy", {}),
        ("Kotka", {}),
        ("Demo Mökotka Oy", {}),
    ):
        _customer(test_engine, name, **more)

    def names(search: str) -> list[str]:
        items = client.get("/lookups/customers", params={"search": search}).json()["items"]
        return [i["name"] for i in items]

    # exact, start, start of a word, elsewhere in the name, and then the city
    ranked = ["Kotka", "Kotkan Demo Oy", "Demo Kotka Oy", "Demo Mökotka Oy", "Demo Aho Oy"]
    assert names("kotka") == ranked
    assert names("48100") == names("1234567") == ["Demo Aho Oy"]
    assert names("100%") == []


def test_places_are_ordered_by_the_best_match(
    client: TestClient, planner: User, test_engine: Engine
) -> None:
    for name in ("Demo Aho Site", "Demo Site Port", "Portti Demo Site"):
        city = "Port" if name == "Demo Aho Site" else "Kotka"
        _location(test_engine, name, city=city)
    items = client.get("/lookups/locations", params={"search": "port"}).json()["items"]
    assert [i["name"] for i in items] == ["Portti Demo Site", "Demo Site Port", "Demo Aho Site"]


def test_lookups_offer_active_rows_with_their_flags(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    gone = _customer(test_engine, "Demo Gone Oy")
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE customers SET archived_at = now() WHERE id = :id"), {"id": gone})
        conn.execute(
            text("UPDATE locations SET requires_pickup_reference = true WHERE id = :id"),
            {"id": world["mill"]},
        )
    names = [c["name"] for c in client.get("/lookups/customers").json()["items"]]
    assert names == ["Demo Paper Oy", "Demo Papier GmbH"]
    found = client.get("/lookups/customers", params={"search": "papier"}).json()["items"]
    assert [c["name"] for c in found] == ["Demo Papier GmbH"]
    assert "customer_reference_required" in found[0]
    # the form tells an internal order apart from the type, as the server does (D140, P6)
    assert found[0]["type"] == "customer"

    places = client.get("/lookups/locations", params={"search": "mill"}).json()["items"]
    assert places[0]["requires_pickup_reference"] is True
    assert places[0]["requires_delivery_reference"] is False
    assert places[0]["timezone"] == "Europe/Helsinki"

    primary = _insert(
        test_engine,
        "contacts",
        customer_id=world["customer"],
        name="Demo Zeta",
        role="orders",
        is_primary=True,
    )
    _contact(test_engine, world["customer"])
    contacts = client.get(
        "/lookups/contacts", params={"customer_id": str(world["customer"])}
    ).json()["items"]
    assert contacts[0]["id"] == str(primary)
    assert client.get("/lookups/contacts").status_code == 422


def test_the_earlier_consignees_of_a_shipper(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    def pairs() -> list[tuple[str, str]]:
        params = {"shipper_customer_id": str(world["customer"])}
        items = client.get(EARLIER, params=params).json()["items"]
        return [(i["consignee"]["name"], i["delivery_location"]["name"]) for i in items]

    def order(consignee: uuid.UUID, place: uuid.UUID, *, confirm: bool = True) -> dict[str, Any]:
        body = _example(
            world, consignee_customer_id=str(consignee), delivery_location_id=str(place)
        )
        created = _create(client, body)
        if confirm:
            response = _confirm(client, created)
            assert response.status_code == 200, response.text
            created = response.json()
        return created

    warehouse = world["warehouse"]
    first = ("Demo Papier GmbH", "Demo Papier Lager Site")
    order(world["consignee"], warehouse, confirm=False)
    assert pairs() == []  # a draft
    order(world["consignee"], warehouse)
    others = [_customer(test_engine, f"Demo C{i} Oy") for i in range(5)]
    for other in others:
        order(other, warehouse)
    # the five latest, the latest first
    assert pairs() == [(f"Demo C{i} Oy", first[1]) for i in (4, 3, 2, 1, 0)]
    order(world["consignee"], warehouse)
    assert pairs()[:2] == [first, ("Demo C4 Oy", first[1])]  # once, by its latest order
    cancelled = order(_customer(test_engine, "Demo D Oy"), warehouse)
    client.post(
        f"/orders/{cancelled['id']}/cancel",
        json={"expected_updated_at": cancelled["updated_at"], "reason": "Demo"},
    )
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE customers SET archived_at = now() WHERE id = :id"), {"id": others[4]}
        )
    names = [name for name, _ in pairs()]
    assert names == ["Demo Papier GmbH", *(f"Demo C{i} Oy" for i in (3, 2, 1, 0))]
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE locations SET archived_at = now() WHERE id = :id"), {"id": warehouse}
        )
    assert pairs() == []


def test_the_required_fields_follow_the_choices_and_the_payer(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    def required(**body: Any) -> set[str]:
        response = client.post("/orders/required-fields", json=body)
        assert response.status_code == 200, response.text
        return set(response.json()["fields"])

    assert {"customer_id", "load_type", "lines"} <= required()
    line = {"lines": [{"pallet_type": "EUR"}], "load_type": "LTL"}
    assert "lines[0].quantity" in required(**line)
    assert "lines[0].package_type" not in required(**line)
    # the PO number: the orderer's wish, or the suggested or chosen payer's (D138)
    _set_flag(test_engine, world["consignee"], "po_required")
    parties = {
        "customer_id": str(world["customer"]),
        "shipper_customer_id": str(world["customer"]),
        "consignee_customer_id": str(world["consignee"]),
    }
    assert "po_number" not in required(**parties, incoterm_code="DAP")
    assert "po_number" in required(**parties, incoterm_code="EXW")
    manual = {"payer_customer_id": str(world["consignee"]), "payer_source": "manual"}
    assert "po_number" in required(**parties, **manual)
    unknown = client.post("/orders/required-fields", json={"customer_id": str(uuid.uuid4())})
    assert unknown.status_code == 422 and unknown.json()["detail"]["code"] == "customer_invalid"
    many = client.post("/orders/required-fields", json={"lines": [{}] * 201})
    assert many.status_code == 422


def _set_flag(engine: Engine, customer: uuid.UUID, flag: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE customers SET {flag} = true WHERE id = :id"), {"id": customer})


def test_a_new_package_type_is_on_the_list_and_an_old_text_stays(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    def refused(response: Any) -> list[str]:
        assert response.status_code == 422, response.text
        findings = response.json()["detail"]["findings"]
        assert {f["code"] for f in findings} == {"package_type_unknown"}
        return [f["path"] for f in findings]

    body = _example(world)
    body["lines"][0] |= {"package_type": "Demo pall", "inner_package_type": "Demo ktn"}
    assert refused(client.post("/orders", json=body)) == [
        "lines[0].package_type",
        "lines[0].inner_package_type",
    ]
    order = _create(client, _example(world))
    with test_engine.begin() as conn:  # from before the list
        conn.execute(text("UPDATE order_lines SET package_type = 'Demo pall'"))
    order = client.get(f"/orders/{order['id']}").json()
    assert "package_type_unknown" not in _codes(order["findings"])
    lines = _as_input(order)["lines"]
    order = _put(client, order, lines=[lines[0] | {"quantity": 21}]).json()
    assert order["lines"][0]["package_type"] == "Demo pall"
    order = _confirm(client, order).json()
    assert order["status"] == "open"
    copy = client.post(f"/orders/{order['id']}/copy").json()
    assert copy["lines"][0]["package_type"] == "Demo pall"
    # changed by hand or on another line, it is a new value
    line = _as_input(order)["lines"][0]
    assert refused(_put(client, order, lines=[line | {"package_type": "Demo lava"}]))
    assert refused(_put(client, order, lines=[line, line | {"id": None}])) == [
        "lines[1].package_type"
    ]
    changed = _put(client, order, lines=[line | {"package_type": "piece"}])
    assert changed.json()["lines"][0]["package_type"] == "piece"


# --- the order code race (D130)


def test_a_waiting_confirmation_gets_the_next_number_after_the_lock(
    test_engine: Engine,
) -> None:
    """Deterministic: while one transaction holds the counter row, another cannot reserve; when
    the first rolls back, the second gets the same number, so the series has no gap."""
    factory = sessionmaker(bind=test_engine)
    with factory() as first, first.begin():
        assert allocate_order_code(first) == "FF-000001"
        with factory() as second:
            second.execute(text("SET LOCAL lock_timeout = '200ms'"))
            with pytest.raises(OperationalError, match="lock timeout"):
                allocate_order_code(second)
            second.rollback()
        first.rollback()
    with factory() as third, third.begin():
        assert allocate_order_code(third) == "FF-000001"


def test_parallel_confirmations_through_the_service_get_unique_consecutive_codes(
    test_engine: Engine, world: dict[str, uuid.UUID]
) -> None:
    """Eight drafts confirmed at once, each in its own session: unique, consecutive codes."""
    from datetime import UTC, date, datetime

    from db.orders import OrderData, confirm_order, create_order, lock_order

    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    example = _example(world)
    fields = {
        "customer_id": world["customer"],
        "shipper_customer_id": world["customer"],
        "consignee_customer_id": world["consignee"],
        "pickup_location_id": world["mill"],
        "delivery_location_id": world["warehouse"],
        "load_type": "PTL",
        "incoterm_code": "DAP",
        "incoterm_place": "Hamburg",
        "pickup_earliest_date": date(2026, 12, 15),
        "pickup_latest_date": date(2026, 12, 15),
        "delivery_earliest_date": date(2026, 12, 17),
        "delivery_latest_date": date(2026, 12, 17),
        "delivery_time_type": "ETA",
    }
    line = example["lines"][0] | {"weight_kg": Decimal(5000)}
    ids = []
    with factory() as session, session.begin():
        for number in range(8):
            data = OrderData({**fields, "customer_reference": f"DEMO-{number}"}, [line])
            ids.append(create_order(session, data, changed_by=None, today=date(2026, 12, 12)).id)

    codes: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(len(ids))

    def worker(order_id: uuid.UUID) -> None:
        try:
            with factory() as session, session.begin():
                barrier.wait(timeout=10)
                order = lock_order(session, order_id)
                confirm_order(
                    session, order, changed_by=None, today=date(2026, 12, 12), now=datetime.now(UTC)
                )
                codes.append(str(order.order_code))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors
    assert sorted(codes) == [f"FF-{n:06d}" for n in range(1, 9)]


# --- review fixes: dangerous goods order, the payer, delivered orders, deletion version


def _dg(un: str, line_index: int | None) -> dict[str, Any]:
    return {"line_index": line_index, "un_number": un, "hazard_class": "3"}


def test_several_dangerous_goods_rows_keep_their_order_and_follow_reordered_lines(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    second_line = {"description": "Demo drums", "quantity": 4, "package_type": "drum"}
    body = _example(world, dangerous_goods=[_dg("1263", 1), _dg("1993", 0), _dg("1203", None)])
    body["lines"].append(second_line)
    order = _create(client, body)
    assert [d["un_number"] for d in order["dangerous_goods"]] == ["1263", "1993", "1203"]
    assert [d["line_index"] for d in order["dangerous_goods"]] == [1, 0, None]

    # an unchanged save in another row order changes nothing (rows compared as a set)
    order = client.get(f"/orders/{order['id']}").json()
    reordered = _as_input(order)
    reordered["dangerous_goods"] = list(reversed(reordered["dangerous_goods"]))
    response = client.put(f"/orders/{order['id']}", json=reordered)
    assert response.status_code == 200
    assert len(client.get(f"/orders/{order['id']}/history").json()["items"]) == 1

    # swap the lines: the dangerous goods rows follow their lines by id
    body = _as_input(order)
    body["lines"] = list(reversed(body["lines"]))
    body["dangerous_goods"] = [
        {**d, "line_index": None if d["line_index"] is None else 1 - d["line_index"]}
        for d in body["dangerous_goods"]
    ]
    swapped = client.put(f"/orders/{order['id']}", json=body).json()
    by_un = {d["un_number"]: d["line_index"] for d in swapped["dangerous_goods"]}
    assert by_un == {"1263": 0, "1993": 1, "1203": None}
    assert swapped["lines"][0]["description"] == "Demo drums"


def test_a_note_does_not_derive_the_payer_again(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    """Rule 8: the suggested payer changes only when what it follows changes."""
    order = _confirm(client, _create(client, _example(world))).json()
    assert order["payer_customer_id"] == str(world["customer"])
    # a stored suggested payer that no longer matches the rule (e.g. the rule or data changed)
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE orders SET payer_customer_id = :p WHERE id = :id"),
            {"p": world["consignee"], "id": order["id"]},
        )
    order = client.get(f"/orders/{order['id']}").json()
    noted = _put(client, order, note_internal="Demo note").json()
    assert noted["payer_customer_id"] == str(world["consignee"])
    terms = _put(client, noted, incoterm_code="FCA").json()
    assert terms["payer_customer_id"] == str(world["consignee"])  # suggested again: FCA
    prepaid = _put(client, terms, incoterm_code="DAP").json()
    assert prepaid["payer_customer_id"] == str(world["customer"])


def test_a_later_requirement_does_not_stop_a_note_on_a_delivered_order(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], "delivered")
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE customers SET po_required = true"))
    order = client.get(f"/orders/{order['id']}").json()
    assert "missing_po_number" in _codes(order["findings"])
    assert _put(client, order, note_internal="Demo").status_code == 200


def test_a_later_requirement_does_not_stop_other_changes_on_a_confirmed_order(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    with_po = _confirm(client, _create(client, _example(world, po_number="DEMO-PO-1"))).json()
    without = _confirm(client, _create(client, _example(world, po_number=None))).json()
    with test_engine.begin() as conn:
        conn.execute(text("UPDATE customers SET po_required = true"))
    without = client.get(f"/orders/{without['id']}").json()
    assert "missing_po_number" in _codes(without["findings"])
    # the finding was there before the save: other changes still go through
    assert _put(client, without, note_internal="Demo").status_code == 200
    # removing a required value is a new finding and is refused
    with_po = client.get(f"/orders/{with_po['id']}").json()
    removed = _put(client, with_po, po_number=None)
    assert removed.status_code == 422
    assert "missing_po_number" in _codes(removed.json()["detail"]["findings"])


def test_a_closed_order_answers_not_editable_before_checking_references(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _confirm(client, _create(client, _example(world))).json()
    _set_status(test_engine, order["id"], "invoiced")
    order = client.get(f"/orders/{order['id']}").json()
    response = _put(client, order, pickup_location_id=str(uuid.uuid4()))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_editable"


def test_a_deletion_with_a_version_is_refused_when_the_draft_changed(
    client: TestClient, planner: User, world: dict[str, uuid.UUID]
) -> None:
    draft = _create(client, _example(world))
    saved = _put(client, draft, note_internal="Demo").json()
    stale = client.delete(
        f"/orders/{draft['id']}", params={"expected_updated_at": draft["updated_at"]}
    )
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale")
    fresh = client.delete(
        f"/orders/{draft['id']}", params={"expected_updated_at": saved["updated_at"]}
    )
    assert fresh.status_code == 204


def test_a_copy_keeps_a_reference_archived_since(
    client: TestClient, planner: User, world: dict[str, uuid.UUID], test_engine: Engine
) -> None:
    order = _create(client, _example(world))
    with test_engine.begin() as conn:
        conn.execute(
            text("UPDATE locations SET archived_at = now() WHERE id = :id"), {"id": world["mill"]}
        )
    copied = client.post(f"/orders/{order['id']}/copy")
    assert copied.status_code == 201
    assert copied.json()["pickup_location_id"] == str(world["mill"])
