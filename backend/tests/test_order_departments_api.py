"""2C-1d PR 1 through the API: the department (D141), the paying company (D142), what a goods
line needs (D143) and the instruction visibility default (D99)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from db.models import User
from domain.roles import Role
from tests.test_orders_api import (
    _as_input,
    _codes,
    _confirm,
    _create,
    _example,
    _put,
    _set_status,
    _sign_in,
    planner,
    world,
)
from tests.test_registers_db import _customer, _insert

__all__ = ["planner", "world"]  # fixtures
pytestmark = pytest.mark.usefixtures("clean_registers")
World = dict[str, uuid.UUID]


@pytest.fixture
def thermo(test_engine: Engine, world: World) -> uuid.UUID:
    return _insert(test_engine, "departments", name="Lämpösäädelty, kotimaa", sort_order=1)


def _run(engine: Engine, sql: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql), params)


def _get(client: TestClient, order: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = client.get(f"/orders/{order['id']}").json()
    return result


def _open(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = _confirm(client, _create(client, body))
    assert response.status_code == 200, response.text
    order: dict[str, Any] = response.json()
    return order


def _move(client: TestClient, order: dict[str, Any], department: uuid.UUID, **body: Any) -> Any:
    return client.post(
        f"/orders/{order['id']}/move-department",
        json={
            "expected_updated_at": order["updated_at"],
            "department_id": str(department),
            **body,
        },
    )


def _without_department(engine: Engine, order: dict[str, Any]) -> None:
    """As an order confirmed before D141."""
    _run(
        engine,
        "UPDATE orders SET department_id = NULL, department_source = NULL WHERE id = :i",
        i=order["id"],
    )


def _department(order: dict[str, Any]) -> tuple[str | None, str | None]:
    return order["department_id"], order["department_source"]


# --- D141: the suggestion


def test_the_orderers_department_is_suggested_and_follows_the_orderer(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    draft = _create(client, _example(world))
    assert _department(draft) == (str(world["department"]), "customer")
    assert draft["names"]["department"] == {
        "id": str(world["department"]),
        "name": "Yleisrahti, kansainvälinen",
        "archived": False,
    }
    dairy = _customer(test_engine, "Demo Meijeri Oy", default_department_id=thermo)
    moved = _put(client, draft, customer_id=str(dairy)).json()
    assert _department(moved) == (str(thermo), "customer")
    # one chosen by hand stays when the orderer changes
    chosen = _put(
        client, moved, department_id=str(world["department"]), department_source="manual"
    ).json()
    kept = _put(client, chosen, customer_id=str(world["consignee"])).json()
    assert _department(kept) == (str(world["department"]), "manual")
    # clearing it asks for the suggestion again
    cleared = _put(
        client, kept, customer_id=str(dairy), department_id=None, department_source=None
    ).json()
    assert _department(cleared) == (str(thermo), "customer")


def test_a_later_default_does_not_change_a_saved_draft(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    draft = _create(client, _example(world))
    _run(test_engine, "UPDATE customers SET default_department_id = :d", d=thermo)
    saved = _put(client, draft, note_internal="Demo").json()
    assert _department(saved) == (str(world["department"]), "customer")


def test_the_users_own_department_is_the_second_choice_and_archived_ones_are_passed(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    body = _example(world, customer_id=str(world["consignee"]))  # has no default department
    assert _department(_create(client, body)) == (None, None)
    client.patch("/auth/me/preferences", json={"department_id": str(thermo)})
    assert _department(_create(client, body)) == (str(thermo), "user")
    _run(
        test_engine,
        "UPDATE departments SET archived_at = now() WHERE id = :d",
        d=world["department"],
    )
    # the orderer's default is archived: the user's own comes next
    assert _department(_create(client, _example(world))) == (str(thermo), "user")
    refused = client.post(
        "/orders",
        json=_example(world, department_id=str(world["department"]), department_source="manual"),
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == {"code": "department_invalid", "field": "department_id"}


def test_the_department_lookup_lists_the_active_ones_in_their_order(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    _insert(test_engine, "departments", name="Demo old", archived_at="2026-01-01")
    names = [d["name"] for d in client.get("/lookups/departments").json()["items"]]
    assert names == ["Yleisrahti, kansainvälinen", "Lämpösäädelty, kotimaa"]


# --- D141: required at confirmation


def test_a_draft_may_lack_the_department_but_a_confirmation_may_not(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    _run(test_engine, "UPDATE customers SET default_department_id = NULL")
    draft = _create(client, _example(world))
    refused = _confirm(client, draft)
    assert refused.status_code == 422
    assert _codes(refused.json()["detail"]["findings"]) == {"missing_department"}
    # nothing to choose from: the finding says so
    _run(test_engine, "UPDATE departments SET archived_at = now()")
    assert "no_departments" in _codes(_get(client, draft)["findings"])


def test_an_order_confirmed_without_a_department_can_still_be_edited(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    order = _open(client, _example(world))
    _without_department(test_engine, order)
    old = _get(client, order)
    assert "missing_department" in _codes(old["findings"])
    saved = _put(client, old, note_internal="Demo")
    assert saved.status_code == 200, saved.text
    # not filled in unnoticed either
    assert _department(saved.json()) == (None, None)


# --- D141: Siirrä osastolle


def test_a_confirmed_orders_department_changes_only_by_moving_it(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    order = _open(client, _example(world))
    assert order["actions"]["can_move_department"] is True
    refused = _put(client, order, department_id=str(thermo), department_source="manual")
    assert refused.status_code == 409
    assert refused.json()["detail"]["fields"] == ["department_id"]

    for reason in ({}, {"reason": None}, {"reason": "  "}):
        response = _move(client, order, thermo, **reason)
        assert response.status_code == 422, reason
    assert _get(client, order)["department_id"] == str(world["department"])

    moved = _move(client, order, thermo, reason=" Demo: chilled goods after all ")
    assert moved.status_code == 200, moved.text
    assert _department(moved.json()) == (str(thermo), "manual")
    assert moved.json()["updated_at"] != order["updated_at"]

    history = client.get(f"/orders/{order['id']}/history").json()
    entries = {e["field"]: e for e in history["items"][0]["entries"]}
    assert entries["department_id"]["reason"] == "Demo: chilled goods after all"
    assert entries["department_id"]["old_value"] == str(world["department"])
    assert entries["department_id"]["new_value"] == str(thermo)
    assert all(e["reason"] is None for f, e in entries.items() if f != "department_id")
    assert history["items"][0]["changed_by_email"] == planner.email
    assert history["names"] == {
        str(world["department"]): "Yleisrahti, kansainvälinen",
        str(thermo): "Lämpösäädelty, kotimaa",
    }
    # the agreed values stay as confirmed
    with test_engine.connect() as conn:
        snapshot = conn.execute(text("SELECT confirmed_snapshot FROM orders")).scalar_one()
    assert snapshot["department_id"] == str(world["department"])


def test_the_first_department_of_a_confirmed_order_needs_no_reason_but_is_logged(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    order = _open(client, _example(world))
    _without_department(test_engine, order)
    given = _move(client, _get(client, order), thermo)
    assert given.status_code == 200, given.text
    assert "missing_department" not in _codes(given.json()["findings"])
    history = client.get(f"/orders/{order['id']}/history").json()
    entry = next(e for e in history["items"][0]["entries"] if e["field"] == "department_id")
    assert (entry["old_value"], entry["new_value"], entry["reason"]) == (None, str(thermo), None)


def test_a_move_is_refused_when_stale_unchanged_unknown_or_in_a_closed_state(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    draft = _create(client, _example(world))
    assert draft["actions"]["can_move_department"] is False
    assert _move(client, draft, thermo, reason="Demo").status_code == 409  # edited instead
    order = _confirm(client, draft).json()
    stale = _move(client, draft, thermo, reason="Demo")
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale")
    same = _move(client, order, world["department"], reason="Demo")
    assert (same.status_code, same.json()["detail"]) == (422, "department_unchanged")
    unknown = _move(client, order, uuid.uuid4(), reason="Demo")
    assert (unknown.status_code, unknown.json()["detail"]["code"]) == (422, "department_invalid")
    _run(test_engine, "UPDATE departments SET archived_at = now() WHERE id = :d", d=thermo)
    assert _move(client, order, thermo, reason="Demo").status_code == 422

    _run(test_engine, "UPDATE departments SET archived_at = NULL")
    _set_status(test_engine, order["id"], "delivered")
    delivered = _move(client, _get(client, order), thermo, reason="Demo")
    assert delivered.status_code == 200, delivered.text
    _set_status(test_engine, order["id"], "invoiced")
    invoiced = _get(client, order)
    assert invoiced["actions"]["can_move_department"] is False
    closed = _move(client, invoiced, world["department"], reason="Demo")
    assert (closed.status_code, closed.json()["detail"]["code"]) == (409, "not_editable")


def test_a_viewer_sees_every_department_but_moves_nothing(
    client: TestClient, add_user: Callable[..., User], world: World, thermo: uuid.UUID
) -> None:
    _sign_in(client, add_user, Role.ADMIN)
    order = _open(client, _example(world))
    _sign_in(client, add_user, Role.VIEWER)
    client.patch("/auth/me/preferences", json={"department_id": str(thermo)})
    assert _get(client, order)["department_id"] == str(world["department"])
    assert client.get("/orders").json()["total"] == 1
    assert _move(client, order, thermo, reason="Demo").status_code == 403


# --- D142: the paying company


@pytest.fixture
def group(test_engine: Engine, world: World) -> uuid.UUID:
    """The shipper's paying company, which itself is invoiced to a further one."""
    parent = _customer(test_engine, "Demo Emo Oy")
    company = _customer(test_engine, "Demo Paper Konserni Oy", invoice_customer_id=parent)
    _run(
        test_engine,
        "UPDATE customers SET invoice_customer_id = :g WHERE id = :c",
        g=company,
        c=world["customer"],
    )
    return company


def _payer(order: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(
        order[k]
        for k in ("payer_customer_id", "payer_source", "payer_party_customer_id", "freight_terms")
    )


def test_the_shippers_paying_company_pays_with_the_shippers_terms(
    client: TestClient, planner: User, world: World, group: uuid.UUID
) -> None:
    draft = _create(client, _example(world))
    shipper = str(world["customer"])
    assert _payer(draft) == (str(group), "incoterm", shipper, "prepaid")  # one step only
    assert draft["names"]["payer_party"]["name"] == "Demo Paper Oy"
    suggestion = draft["payer_suggestion"]
    assert (suggestion["customer_name"], suggestion["party_name"]) == (
        "Demo Paper Konserni Oy",
        "Demo Paper Oy",
    )
    # the consignee has no paying company
    collect = _put(client, draft, incoterm_code="FCA").json()
    assert _payer(collect) == (str(world["consignee"]), "incoterm", None, "collect")


def test_a_manual_payer_stays_and_knows_the_party_it_pays_for(
    client: TestClient, planner: User, world: World, group: uuid.UUID, test_engine: Engine
) -> None:
    manual = {"payer_customer_id": str(group), "payer_source": "manual", "incoterm_code": "FCA"}
    order = _create(client, _example(world, **manual))
    assert _payer(order) == (str(group), "manual", str(world["customer"]), "prepaid")
    # a payer that is no party's company is a third party
    other = _customer(test_engine, "Demo Muu Oy")
    third = _put(client, order, payer_customer_id=str(other)).json()
    assert _payer(third) == (str(other), "manual", None, "third_party")


@pytest.mark.parametrize("source", ["incoterm", "manual"])
def test_a_changed_customer_card_does_not_change_a_confirmed_order(
    client: TestClient,
    planner: User,
    world: World,
    group: uuid.UUID,
    test_engine: Engine,
    source: str,
) -> None:
    """The payer, the party and the freight terms stay as agreed, also through a later save."""
    body = _example(world)
    if source == "manual":
        body |= {"payer_customer_id": str(group), "payer_source": "manual"}
    order = _open(client, body)
    agreed = _payer(order)
    assert agreed == (str(group), source, str(world["customer"]), "prepaid")
    other = _customer(test_engine, "Demo Uusi Konserni Oy")
    for company in (other, None):
        _run(
            test_engine,
            "UPDATE customers SET invoice_customer_id = :g WHERE id = :c",
            g=company,
            c=world["customer"],
        )
        now = _get(client, order)
        assert _payer(now) == agreed
        saved = _put(client, now, note_internal=f"Demo {company}")
        assert saved.status_code == 200, saved.text
        assert _payer(saved.json()) == agreed
    with test_engine.connect() as conn:
        snapshot = conn.execute(text("SELECT confirmed_snapshot FROM orders")).scalar_one()
    assert snapshot["payer_customer_id"] == str(group)
    assert snapshot["payer_party_customer_id"] == str(world["customer"])


def test_the_database_refuses_a_customer_that_is_invoiced_to_itself(
    test_engine: Engine, world: World
) -> None:
    with pytest.raises(IntegrityError, match="ck_customers_invoice_customer"):
        _run(test_engine, "UPDATE customers SET invoice_customer_id = id")
    with pytest.raises(IntegrityError, match="ck_customers_invoice_customer"):
        _customer(
            test_engine,
            "Demo Oma Oy",
            type="own_company",
            invoice_customer_id=world["customer"],
        )


# --- D143


_LINE = {
    "description": "Demo printing paper",
    "package_type": "pallet",
    "quantity": 10,
    "pallet_type": "EUR",
    "weight_kg": "2500",
}


def test_an_old_lack_does_not_stop_removing_another_line(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    """The old finding moves from lines[1] to lines[0]: it is the same line's, so not new."""
    order = _open(client, _example(world, lines=[_LINE, _LINE]))
    _run(test_engine, "UPDATE order_lines SET weight_kg = NULL WHERE line_no = 2")
    old = _get(client, order)
    assert [f["path"] for f in old["findings"] if f["code"] == "missing_line_weight"] == [
        "lines[1].weight_kg"
    ]
    second = _as_input(old)["lines"][1]
    saved = _put(client, old, lines=[second])
    assert saved.status_code == 200, saved.text
    assert [line["id"] for line in saved.json()["lines"]] == [second["id"]]


def test_a_new_lack_is_refused_also_beside_an_old_one(
    client: TestClient, planner: User, world: World, test_engine: Engine
) -> None:
    order = _open(client, _example(world, lines=[_LINE, _LINE]))
    _run(test_engine, "UPDATE order_lines SET weight_kg = NULL WHERE line_no = 1")
    old = _get(client, order)
    first, second = _as_input(old)["lines"]
    # the other line loses its weight, or a new line comes to the old one's place without one
    for lines in ([first, second | {"weight_kg": None}], [_LINE | {"weight_kg": None}, second]):
        refused = _put(client, old, lines=lines)
        assert refused.status_code == 422
        assert "missing_line_weight" in _codes(refused.json()["detail"]["findings"])


def test_the_confirmation_changes_no_entered_value(
    client: TestClient, planner: User, world: World
) -> None:
    """A deviating LDM and an 06:00 stay as entered; the finding is only a warning (rule 8)."""
    draft = _create(client, _example(world, lines=[_LINE | {"declared_ldm": "9.0"}]))
    assert "line_ldm_deviates" in _codes(draft["findings"])
    order = _confirm(client, draft).json()
    assert order["status"] == "open"
    unchanged = {k: v for k, v in _as_input(draft).items() if k != "expected_updated_at"}
    assert {k: _as_input(order)[k] for k in unchanged} == unchanged


def test_a_time_is_the_places_local_time_also_when_entered_before_the_place(
    client: TestClient, planner: User, world: World
) -> None:
    """Helsinki and Berlin: choosing, changing or confirming never shifts the clock time."""
    body = _example(world, pickup_location_id=None, delivery_location_id=None)
    draft = _create(client, body)
    placed = _put(
        client,
        draft,
        pickup_location_id=str(world["mill"]),
        delivery_location_id=str(world["warehouse"]),
    ).json()
    swapped = _put(
        client,
        placed,
        pickup_location_id=str(world["warehouse"]),
        delivery_location_id=str(world["mill"]),
    ).json()
    assert swapped["names"]["pickup_location"]["timezone"] == "Europe/Berlin"
    order = _confirm(client, swapped).json()
    for saved in (draft, placed, swapped, order):
        assert (saved["pickup"], saved["delivery"]) == (body["pickup"], body["delivery"])


def test_the_order_of_two_times_is_judged_in_their_own_time_zones(
    client: TestClient, planner: User, world: World
) -> None:
    """Pickup in Helsinki 12:00 (10:00 UTC), delivery in Berlin 11:30 (10:30 UTC) the same day:
    the clock goes back, the time does not. The other way round it does."""
    day = "2026-12-15"
    windows = {
        "pickup": {
            "earliest_date": day,
            "earliest_time": "12:00:00",
            "latest_date": day,
            "latest_time": "12:00:00",
        },
        "delivery": {
            "earliest_date": day,
            "earliest_time": "11:30:00",
            "latest_date": day,
            "latest_time": "11:30:00",
        },
    }
    east_to_west = _create(client, _example(world, **windows))
    assert "delivery_before_pickup" not in _codes(east_to_west["findings"])
    west_to_east = _put(
        client,
        east_to_west,
        pickup_location_id=str(world["warehouse"]),
        delivery_location_id=str(world["mill"]),
    ).json()
    assert "delivery_before_pickup" in _codes(west_to_east["findings"])


# --- D99: the instruction visibility


def test_a_new_order_prints_its_instructions_and_a_save_keeps_the_stored_choice(
    client: TestClient, planner: User, world: World
) -> None:
    names = ("pickup_instruction_visibility", "delivery_instruction_visibility")
    draft = _create(client, _example(world))
    assert [draft[n] for n in names] == ["print", "print"]
    internal = _put(client, draft, pickup_instruction_visibility="internal").json()
    body = {k: v for k, v in _as_input(internal).items() if k not in names}
    kept = client.put(f"/orders/{draft['id']}", json=body | {"note_internal": "Demo"})
    assert kept.status_code == 200, kept.text
    assert [kept.json()[n] for n in names] == ["internal", "print"]
    # a copy keeps the choice and the department
    copied = client.post(f"/orders/{draft['id']}/copy").json()
    assert [copied[n] for n in names] == ["internal", "print"]
    assert _department(copied) == (str(world["department"]), "customer")


# --- a save or a copy that names no payer or department


@pytest.mark.parametrize("confirmed", [False, True])
def test_a_save_that_leaves_out_the_payer_and_the_department_keeps_them(
    client: TestClient,
    planner: User,
    world: World,
    group: uuid.UUID,
    thermo: uuid.UUID,
    test_engine: Engine,
    confirmed: bool,
) -> None:
    body = _example(world, department_id=str(thermo), department_source="manual")
    order = _open(client, body) if confirmed else _create(client, body)
    agreed = _payer(order)
    assert agreed == (str(group), "incoterm", str(world["customer"]), "prepaid")
    other = _customer(test_engine, "Demo Uusi Konserni Oy")
    _run(
        test_engine,
        "UPDATE customers SET invoice_customer_id = :g WHERE id = :c",
        g=other,
        c=world["customer"],
    )
    left_out = ("payer_customer_id", "payer_source", "department_id", "department_source")
    values = {k: v for k, v in _as_input(order).items() if k not in left_out}
    saved = client.put(f"/orders/{order['id']}", json=values | {"note_internal": "Demo"})
    assert saved.status_code == 200, saved.text
    assert _payer(saved.json()) == agreed
    assert _department(saved.json()) == (str(thermo), "manual")


def test_a_department_sent_without_a_source_is_the_users_choice(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID
) -> None:
    order = _create(client, _example(world, department_id=str(thermo)))
    assert _department(order) == (str(thermo), "manual")


def test_a_copy_does_not_take_an_archived_department(
    client: TestClient, planner: User, world: World, thermo: uuid.UUID, test_engine: Engine
) -> None:
    order = _open(client, _example(world, department_id=str(thermo), department_source="manual"))
    _run(test_engine, "UPDATE departments SET archived_at = now() WHERE id = :i", i=thermo)
    copied = client.post(f"/orders/{order['id']}/copy").json()
    assert _department(copied) == (str(world["department"]), "customer")
    # the source keeps its own
    assert _get(client, order)["department_id"] == str(thermo)
