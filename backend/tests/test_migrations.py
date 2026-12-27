import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from db.models import User
from tests.conftest import truncate

# The order downgrade refuses while orders, audit rows or holds exist, so every test here starts
# from an empty set of them.
ORDER_CLEANUP = "orders, audit_log, holds, order_code_counters, customers"


@pytest.fixture(autouse=True)
def _no_order_data(test_engine: Engine) -> None:
    _clean_order_data(test_engine)
    _clean_trips(test_engine)  # the trip downgrade refuses its own data the same way


def _config(engine: Engine) -> Config:
    backend = Path(__file__).parent.parent
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.set_main_option(
        "sqlalchemy.url", engine.url.render_as_string(hide_password=False).replace("%", "%%")
    )
    return cfg


def test_upgrade_creates_auth_tables_and_downgrade_removes_them(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    tables = set(inspect(test_engine).get_table_names())
    assert {"users", "sessions"} <= tables

    command.downgrade(cfg, "base")
    assert set(inspect(test_engine).get_table_names()) <= {"alembic_version"}

    command.upgrade(cfg, "head")  # leave the shared test database migrated
    assert {"users", "sessions"} <= set(inspect(test_engine).get_table_names())


def test_preferences_migration_adds_and_removes_columns(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    columns = {c["name"]: c for c in inspect(test_engine).get_columns("users")}
    assert columns["theme"]["nullable"] and columns["language"]["nullable"]

    command.downgrade(cfg, "f73b3971a12f")
    names = {c["name"] for c in inspect(test_engine).get_columns("users")}
    assert "theme" not in names and "language" not in names

    command.upgrade(cfg, "head")  # leave the shared test database migrated
    names = {c["name"] for c in inspect(test_engine).get_columns("users")}
    assert {"theme", "language"} <= names


REGISTER_TABLES = {"customers", "locations", "carriers", "drivers", "driver_qualifications"}


def test_registers_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    insp = inspect(test_engine)
    assert set(insp.get_table_names()) >= REGISTER_TABLES
    index_names = {i["name"] for i in insp.get_indexes("customers")}
    assert "uq_customers_one_own_company" in index_names

    command.downgrade(cfg, "a1c4e7d90b25")
    tables = set(inspect(test_engine).get_table_names())
    assert not REGISTER_TABLES & tables
    assert {"users", "sessions"} <= tables  # earlier revisions untouched

    # btree_gist is created by the upgrade and deliberately kept by the downgrade
    with test_engine.connect() as conn:
        assert conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
        ).scalar()

    command.upgrade(cfg, "head")  # leave the shared test database migrated
    assert set(inspect(test_engine).get_table_names()) >= REGISTER_TABLES


def test_model_metadata_matches_migrated_schema(test_engine: Engine) -> None:
    """Alembic autogenerate finds no difference between the models and the migrated database."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    import db.models  # noqa: F401  (registers the models)
    from db.session import Base

    command.upgrade(_config(test_engine), "head")
    with test_engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


FLEET_TABLES = {
    "trucks",
    "dollies",
    "load_units",
    "compartments",
    "reefer_units",
    "reefer_evaporators",
    "equipment_qualifications",
}


def test_fleet_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    insp = inspect(test_engine)
    assert set(insp.get_table_names()) >= FLEET_TABLES
    # every foreign key column of the fleet tables is covered by an index (or a unique constraint)
    for table in FLEET_TABLES:
        covered = {i["column_names"][0] for i in insp.get_indexes(table)} | {
            u["column_names"][0] for u in insp.get_unique_constraints(table)
        }
        for fk in insp.get_foreign_keys(table):
            assert fk["constrained_columns"][0] in covered, (table, fk["name"])

    command.downgrade(cfg, "f0c09cb23c9d")  # revision B only
    tables = set(inspect(test_engine).get_table_names())
    assert not FLEET_TABLES & tables
    assert tables >= REGISTER_TABLES  # revision A and 2B-1 untouched
    carrier_columns = {c["name"] for c in inspect(test_engine).get_columns("carriers")}
    assert {"customer_id", "archived_at"} <= carrier_columns

    command.downgrade(cfg, "c52d8e3f1a47")  # revision A as well
    carrier_columns = {c["name"] for c in inspect(test_engine).get_columns("carriers")}
    assert not {"customer_id", "archived_at"} & carrier_columns

    command.upgrade(cfg, "head")  # leave the shared test database migrated
    assert set(inspect(test_engine).get_table_names()) >= FLEET_TABLES


def test_fleet_downgrade_is_possible_with_data(test_engine: Engine) -> None:
    """Dropping the fleet tables in reverse order works with rows in every table."""
    from tests.test_fleet_db import (
        _body,
        _compartment,
        _equipment,
        _evaporator,
        _reefer,
        _trailer,
        _truck,
    )
    from tests.test_registers_db import _carrier

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        truncate(conn, "equipment_qualifications, trucks, carriers")
    carrier = _carrier(test_engine, "Demo Migration Oy")
    truck = _truck(test_engine, carrier, type="rigid_truck")
    _body(test_engine, carrier, truck)
    unit = _trailer(test_engine, carrier, body_type="reefer")
    machine = _reefer(test_engine, unit)
    _compartment(test_engine, unit, evaporator_id=_evaporator(test_engine, machine, unit))
    _equipment(test_engine, type="atp", load_unit_id=unit)
    try:
        command.downgrade(cfg, "f0c09cb23c9d")
        assert not FLEET_TABLES & set(inspect(test_engine).get_table_names())
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "carriers")
        command.upgrade(cfg, "head")


# --- e0f14a4663b6: one reefer unit with evaporators (D76)


def _old_fd(engine: Engine) -> dict[str, object]:
    """An FD trailer in the d3ad319be9a8 shape: two machines (front diesel, rear hybrid), each
    serving one compartment, with a service period each."""
    from tests.test_fleet_db import _equipment, _trailer
    from tests.test_registers_db import _carrier, _insert

    carrier = _carrier(engine, "Demo Reefer Migration Oy", agreement=None)
    unit = _trailer(engine, carrier, body_type="reefer", model_code="FD", partition=True)
    front = _insert(
        engine,
        "reefer_units",
        load_unit_id=unit,
        position="front",
        unit_name="Demo Chill F",
        power_source="diesel",
    )
    rear = _insert(
        engine,
        "reefer_units",
        load_unit_id=unit,
        position="rear",
        unit_name="Demo Chill R",
        power_source="hybrid",
    )
    for number, machine in ((1, front), (2, rear)):
        _insert(
            engine,
            "compartments",
            load_unit_id=unit,
            reefer_unit_id=machine,
            number=number,
            temperature_min="-25.0",
            temperature_max="8.0",
        )
    _equipment(
        engine,
        type="reefer_service",
        reefer_unit_id=front,
        valid_from="2026-01-01",
        valid_until="2026-06-30",
    )
    return {"unit": unit, "front": front, "rear": rear}


def _at_fleet_tables(engine: Engine) -> Config:
    cfg = _config(engine)
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        truncate(conn, "equipment_qualifications, trucks, carriers")
    command.downgrade(cfg, "d3ad319be9a8")
    return cfg


def test_evaporator_migration_moves_machines_compartments_and_service(
    test_engine: Engine,
) -> None:
    from tests.test_fleet_db import _equipment

    cfg = _at_fleet_tables(test_engine)
    try:
        old = _old_fd(test_engine)
        _equipment(
            test_engine,
            type="reefer_service",
            reefer_unit_id=old["rear"],
            valid_from="2026-07-01",
            valid_until="2027-06-30",
        )
        command.upgrade(cfg, "e0f14a4663b6")
        with test_engine.connect() as conn:
            machines = conn.execute(
                text("SELECT id, unit_name, power_source FROM reefer_units")
            ).all()
            # the front machine is kept, with its own values
            assert [(m.id, m.unit_name, m.power_source) for m in machines] == [
                (old["front"], "Demo Chill F", "diesel")
            ]
            comps = conn.execute(
                text(
                    "SELECT c.number, e.position, e.reefer_unit_id FROM compartments c"
                    " JOIN reefer_evaporators e ON e.id = c.evaporator_id ORDER BY c.number"
                )
            ).all()
            assert [tuple(c) for c in comps] == [
                (1, "front", old["front"]),
                (2, "rear", old["front"]),
            ]
            # both service periods are now on the kept machine
            services = conn.execute(
                text(
                    "SELECT reefer_unit_id FROM equipment_qualifications"
                    " WHERE type = 'reefer_service'"
                )
            ).all()
            assert [s[0] for s in services] == [old["front"], old["front"]]

        command.downgrade(cfg, "d3ad319be9a8")
        with test_engine.connect() as conn:
            restored = conn.execute(
                text(
                    "SELECT r.position, c.number FROM compartments c"
                    " JOIN reefer_units r ON r.id = c.reefer_unit_id ORDER BY c.number"
                )
            ).all()
        assert [tuple(r) for r in restored] == [("front", 1), ("rear", 2)]
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "equipment_qualifications, carriers")
        command.upgrade(cfg, "head")


def test_evaporator_migration_stops_on_overlapping_service_periods(
    test_engine: Engine,
) -> None:
    from tests.test_fleet_db import _equipment

    cfg = _at_fleet_tables(test_engine)
    try:
        old = _old_fd(test_engine)
        _equipment(  # overlaps the front machine's period
            test_engine,
            type="reefer_service",
            reefer_unit_id=old["rear"],
            valid_from="2026-03-01",
            valid_until="2026-12-31",
        )
        with pytest.raises(IntegrityError):
            command.upgrade(cfg, "e0f14a4663b6")
        # the upgrade is one transaction: nothing changed
        with test_engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM reefer_units")).scalar() == 2
            assert "reefer_evaporators" not in inspect(test_engine).get_table_names()
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "equipment_qualifications, carriers")
        command.upgrade(cfg, "head")


def test_evaporator_migration_stops_when_one_machine_serves_two_compartments(
    test_engine: Engine,
) -> None:
    from tests.test_registers_db import _insert

    cfg = _at_fleet_tables(test_engine)
    try:
        old = _old_fd(test_engine)
        _insert(
            test_engine,
            "compartments",
            load_unit_id=old["unit"],
            reefer_unit_id=old["front"],
            number=3,
            temperature_min="2.0",
            temperature_max="8.0",
        )
        with pytest.raises(RuntimeError, match="several compartments"):
            command.upgrade(cfg, "e0f14a4663b6")
        assert "reefer_evaporators" not in inspect(test_engine).get_table_names()
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "equipment_qualifications, carriers")
        command.upgrade(cfg, "head")


def test_evaporator_migration_follows_the_model_code(test_engine: Engine) -> None:
    """FB with only a rear machine gets its evaporator at the front; an FD with one machine gets
    the missing evaporator; a compartment without a machine stays without an evaporator."""
    from tests.test_fleet_db import _trailer
    from tests.test_registers_db import _carrier, _insert

    cfg = _at_fleet_tables(test_engine)
    try:
        carrier = _carrier(test_engine, "Demo Reefer Codes Oy", agreement=None)
        fb = _trailer(test_engine, carrier, body_type="reefer", model_code="FB")
        fd = _trailer(test_engine, carrier, body_type="reefer", model_code="FD", partition=True)
        fb_rear = _insert(
            test_engine,
            "reefer_units",
            load_unit_id=fb,
            position="rear",
            unit_name="Demo Mono",
            power_source="electric",
        )
        _insert(
            test_engine,
            "reefer_units",
            load_unit_id=fd,
            position="front",
            unit_name="Demo Duo",
            power_source="diesel",
        )
        comp = {"temperature_min": "-25.0", "temperature_max": "8.0"}
        _insert(
            test_engine, "compartments", load_unit_id=fb, reefer_unit_id=fb_rear, number=1, **comp
        )
        _insert(test_engine, "compartments", load_unit_id=fd, number=1, **comp)  # no machine
        command.upgrade(cfg, "e0f14a4663b6")
        with test_engine.connect() as conn:
            evaporators = {
                (r.load_unit_id, r.position)
                for r in conn.execute(text("SELECT load_unit_id, position FROM reefer_evaporators"))
            }
            assert evaporators == {(fb, "front"), (fd, "front"), (fd, "rear")}
            comps = {
                r.load_unit_id: r.position
                for r in conn.execute(
                    text(
                        "SELECT c.load_unit_id, e.position FROM compartments c"
                        " LEFT JOIN reefer_evaporators e ON e.id = c.evaporator_id"
                    )
                )
            }
            assert comps == {fb: "front", fd: None}
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "equipment_qualifications, carriers")
        command.upgrade(cfg, "head")


def test_evaporator_migration_stops_on_an_fs_with_two_machines(test_engine: Engine) -> None:
    from tests.test_fleet_db import _trailer
    from tests.test_registers_db import _carrier, _insert

    cfg = _at_fleet_tables(test_engine)
    try:
        carrier = _carrier(test_engine, "Demo Reefer Side Oy", agreement=None)
        fs = _trailer(test_engine, carrier, body_type="reefer", model_code="FS", side_doors=True)
        for position in ("front", "rear"):
            _insert(
                test_engine,
                "reefer_units",
                load_unit_id=fs,
                position=position,
                unit_name="Demo Side",
                power_source="diesel",
            )
        with pytest.raises(RuntimeError, match="FB / FS"):
            command.upgrade(cfg, "e0f14a4663b6")
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "equipment_qualifications, carriers")
        command.upgrade(cfg, "head")


RESTRICTION_TABLES = {
    "countries",
    "country_rules",
    "public_holidays",
    "road_restrictions",
    "road_restriction_windows",
}


def test_restrictions_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "2cb43f9f78c1")
    assert set(inspect(test_engine).get_table_names()) >= RESTRICTION_TABLES

    command.downgrade(cfg, "e0f14a4663b6")
    tables = set(inspect(test_engine).get_table_names())
    assert not RESTRICTION_TABLES & tables
    assert "load_units" in tables  # earlier revisions untouched

    command.upgrade(cfg, "head")
    assert set(inspect(test_engine).get_table_names()) >= RESTRICTION_TABLES


def test_solo_tractor_migration_adds_and_removes_the_column(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "9bb6eb8d032e")
    columns = {c["name"] for c in inspect(test_engine).get_columns("road_restrictions")}
    assert "solo_tractor" in columns
    command.downgrade(cfg, "2cb43f9f78c1")
    columns = {c["name"] for c in inspect(test_engine).get_columns("road_restrictions")}
    assert "solo_tractor" not in columns
    command.upgrade(cfg, "head")


def test_toll_system_migration_allows_an_unrecorded_value(test_engine: Engine) -> None:
    cfg = _config(test_engine)

    def nullable() -> bool:
        columns = inspect(test_engine).get_columns("country_rules")
        return next(c["nullable"] for c in columns if c["name"] == "toll_system")

    command.upgrade(cfg, "c3888037643f")
    assert nullable()
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO countries (code, name_en, name_fi, time_zone, currency, eu_member)"
                " VALUES ('FI', 'Finland', 'Suomi', 'Europe/Helsinki', 'EUR', true)"
                " ON CONFLICT DO NOTHING"
            )
        )
        for valid_from, valid_until, toll in (
            ("2026-01-01", "2026-12-31", None),
            ("2027-01-01", None, "none"),
        ):
            conn.execute(
                text(
                    "INSERT INTO country_rules (id, country, valid_from, valid_until,"
                    " toll_system, source_url, checked_on) VALUES (gen_random_uuid(), 'FI',"
                    " :valid_from, :valid_until, :toll, 'https://example.com', '2026-11-19')"
                ),
                {"valid_from": valid_from, "valid_until": valid_until, "toll": toll},
            )
    command.downgrade(cfg, "9bb6eb8d032e")
    assert not nullable()
    with test_engine.connect() as conn:
        # The row without a toll system is deleted; the recorded one stays.
        assert conn.execute(text("SELECT toll_system FROM country_rules")).scalars().all() == [
            "none"
        ]
        conn.execute(text("DELETE FROM country_rules"))
        conn.commit()
    command.upgrade(cfg, "head")


def test_speed_class_migration_clears_unclassified_speeds(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.downgrade(cfg, "c3888037643f")
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO countries (code, name_en, name_fi, time_zone, currency, eu_member)"
                " VALUES ('FI', 'Finland', 'Suomi', 'Europe/Helsinki', 'EUR', true)"
                " ON CONFLICT DO NOTHING"
            )
        )
        conn.execute(
            text(
                "INSERT INTO country_rules (id, country, valid_from, truck_speed_other_kmh,"
                " source_url, checked_on) VALUES (gen_random_uuid(), 'FI', '2026-01-01', 80,"
                " 'https://example.com', '2026-11-19')"
            )
        )
    command.upgrade(cfg, "47da3484520e")
    with test_engine.begin() as conn:
        # The class is unknown, so the speed becomes unrecorded for the loader to fill in.
        assert (
            conn.execute(text("SELECT truck_speed_other_kmh FROM country_rules")).scalar() is None
        )
        conn.execute(text("DELETE FROM country_rules"))
    command.downgrade(cfg, "c3888037643f")
    columns = {c["name"] for c in inspect(test_engine).get_columns("country_rules")}
    assert "speed_weight_basis" not in columns
    command.upgrade(cfg, "head")


PLACE_TABLES = {
    "parking_details",
    "parking_certifications",
    "border_crossing_details",
    "border_crossing_status_periods",
}


def test_places_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "988966e62624")
    assert set(inspect(test_engine).get_table_names()) >= PLACE_TABLES
    command.downgrade(cfg, "47da3484520e")
    assert not PLACE_TABLES & set(inspect(test_engine).get_table_names())
    # the old type list is back
    with pytest.raises(IntegrityError), test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone)"
                " VALUES ('border_crossing', 'Demo X', 'FI', 'Europe/Helsinki')"
            )
        )
    command.upgrade(cfg, "head")


def test_places_downgrade_drops_parking_rows_but_keeps_the_location(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        location_id = conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone)"
                " VALUES ('parking', 'Demo Parking M', 'FI', 'Europe/Helsinki') RETURNING id"
            )
        ).scalar()
        conn.execute(
            text("INSERT INTO parking_details (location_id) VALUES (:id)"), {"id": location_id}
        )
    try:
        command.downgrade(cfg, "47da3484520e")  # documented: detail rows go with their tables
        with test_engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT count(*) FROM locations WHERE id = :id"), {"id": location_id}
                ).scalar()
                == 1
            )
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM locations WHERE name = 'Demo Parking M'"))
        command.upgrade(cfg, "head")


def test_places_downgrade_stops_while_border_crossings_exist(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone)"
                " VALUES ('border_crossing', 'Demo Crossing M', 'FI', 'Europe/Helsinki')"
            )
        )
    try:
        with pytest.raises(IntegrityError):
            command.downgrade(cfg, "47da3484520e")
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM locations WHERE name = 'Demo Crossing M'"))
        command.upgrade(cfg, "head")


def test_site_storage_wash_migration_adds_and_removes(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "4523ff2f5448")
    tables = set(inspect(test_engine).get_table_names())
    assert {"trailer_storage_rules", "wash_details"} <= tables
    command.downgrade(cfg, "988966e62624")
    insp = inspect(test_engine)
    assert not {"trailer_storage_rules", "wash_details"} & set(insp.get_table_names())
    columns = {c["name"] for c in insp.get_columns("locations")}
    assert not {"forklift_available", "tail_lift_required"} & columns
    assert "trailer_drop_allowed" not in {c["name"] for c in insp.get_columns("parking_details")}
    command.upgrade(cfg, "head")


LINE_TABLES = {
    "line_operators",
    "vessels",
    "vessel_adr_classes",
    "line_routes",
    "line_route_stops",
    "line_schedules",
    "line_schedule_calls",
    "line_departures",
    "line_departure_calls",
}


def test_lines_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "8df1bdeac8a3")
    assert set(inspect(test_engine).get_table_names()) >= LINE_TABLES
    command.downgrade(cfg, "4523ff2f5448")
    assert not LINE_TABLES & set(inspect(test_engine).get_table_names())
    command.upgrade(cfg, "head")


RISK_TABLES = {
    "cargo_crime_reports",
    "cargo_crime_counts",
    "risk_areas",
    "border_wait_observations",
}


def test_risk_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "7767d6908268")
    assert set(inspect(test_engine).get_table_names()) >= RISK_TABLES
    command.downgrade(cfg, "8df1bdeac8a3")
    assert not RISK_TABLES & set(inspect(test_engine).get_table_names())
    command.upgrade(cfg, "head")


def test_routing_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "6b0acbaf3f8c")
    tables = {"routing_preferences", "ltl_linehauls"}
    assert tables <= set(inspect(test_engine).get_table_names())
    command.downgrade(cfg, "7767d6908268")
    assert not tables & set(inspect(test_engine).get_table_names())
    command.upgrade(cfg, "head")


# --- 8f9e8e4c5ed4: dockless terminals (D103) and special trucks (D104)


def test_dockless_and_special_truck_migration_round_trip(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "10744b89c6a5")
    with test_engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone, loading_docks,"
                " cold_storage) VALUES ('terminal', 'Demo Dockless M', 'FI', 'Europe/Helsinki',"
                " 0, false)"
            )
        )
    command.upgrade(cfg, "head")


def test_downgrade_stops_while_a_dockless_terminal_exists(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone, loading_docks,"
                " cold_storage) VALUES ('terminal', 'Demo Dockless M', 'FI', 'Europe/Helsinki',"
                " 0, false)"
            )
        )
    try:
        with pytest.raises(RuntimeError, match="dockless"):
            command.downgrade(cfg, "10744b89c6a5")
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM locations WHERE name = 'Demo Dockless M'"))
        command.upgrade(cfg, "head")


def test_downgrade_stops_while_a_special_truck_exists(test_engine: Engine) -> None:
    from tests.test_fleet_db import _truck
    from tests.test_registers_db import _carrier

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        truncate(conn, "equipment_qualifications, trucks, carriers")
    carrier = _carrier(test_engine, "Demo Special Oy")
    _truck(
        test_engine,
        carrier,
        registration="DEMO-SPECIAL-M1",
        type="rigid_truck",
        length_m="9.50",
        fifth_wheel_from_front_m="7",
    )
    try:
        with pytest.raises(RuntimeError, match="special"):
            command.downgrade(cfg, "10744b89c6a5")
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "carriers")
        command.upgrade(cfg, "head")
    # After a clean downgrade the old type rules are back.
    command.downgrade(cfg, "10744b89c6a5")
    try:
        carrier = _carrier(test_engine, "Demo Special Oy")
        with pytest.raises(IntegrityError):
            # A tractor with a hitch.
            _truck(test_engine, carrier, registration="DEMO-SPECIAL-M2", drawbar_hitch=True)
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "carriers")
        command.upgrade(cfg, "head")


# --- 1812f9ba9c10: terminal forklift and mobile ramp (D106)


def test_terminal_handling_migration_round_trip(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO locations (type, name, country, timezone, loading_docks,"
                " cold_storage, forklift_available, mobile_ramp_available) VALUES ('terminal',"
                " 'Demo Ramp M', 'FI', 'Europe/Helsinki', 2, false, true, true)"
            )
        )
    try:
        command.downgrade(cfg, "8f9e8e4c5ed4")
        columns = {c["name"] for c in inspect(test_engine).get_columns("locations")}
        assert "mobile_ramp_available" not in columns
        with test_engine.connect() as conn:
            forklift = conn.execute(
                text("SELECT forklift_available FROM locations WHERE name = 'Demo Ramp M'")
            ).scalar_one()
        assert forklift is None  # the old CHECK allows it on customer sites only
    finally:
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM locations WHERE name = 'Demo Ramp M'"))
        command.upgrade(cfg, "head")


# --- d5958f658952: load unit securing equipment (D108)


def test_securing_migration_adds_and_removes_columns(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    securing = {
        "lashing_point_count",
        "lashing_point_capacity_dan",
        "load_lock_bars",
        "anti_slip_mats",
    }
    assert securing <= {c["name"] for c in inspect(test_engine).get_columns("load_units")}
    command.downgrade(cfg, "1812f9ba9c10")
    try:
        assert not securing & {c["name"] for c in inspect(test_engine).get_columns("load_units")}
    finally:
        command.upgrade(cfg, "head")


# --- cd1e85922756: load unit extras, tail lift on semi-trailers (D108, D111, D113)


def test_downgrade_stops_while_a_semi_trailer_has_a_tail_lift(test_engine: Engine) -> None:
    from tests.test_fleet_db import _trailer
    from tests.test_registers_db import _carrier

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        truncate(conn, "equipment_qualifications, trucks, carriers")
    carrier = _carrier(test_engine, "Demo Lift Oy")
    _trailer(test_engine, carrier, registration="DEMO-LIFT-M1", tail_lift=True)
    try:
        with pytest.raises(RuntimeError, match="tail lift"):
            command.downgrade(cfg, "d5958f658952")
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "carriers")
        command.upgrade(cfg, "head")
    command.downgrade(cfg, "d5958f658952")
    try:
        columns = {c["name"] for c in inspect(test_engine).get_columns("reefer_units")}
        assert "plug_in_capable" not in columns
    finally:
        command.upgrade(cfg, "head")


def test_plug_in_backfill_follows_the_power_source(test_engine: Engine) -> None:
    from tests.test_fleet_db import _reefer, _trailer
    from tests.test_registers_db import _carrier

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        truncate(conn, "equipment_qualifications, trucks, carriers")
    command.downgrade(cfg, "d5958f658952")
    try:
        carrier = _carrier(test_engine, "Demo Plug Oy")
        units = {
            power: _reefer(
                test_engine,
                _trailer(
                    test_engine,
                    carrier,
                    registration=f"DEMO-PLUG-{power.upper()}",
                    body_type="reefer",
                ),
                power_source=power,
            )
            for power in ("diesel", "electric", "hybrid")
        }
        command.upgrade(cfg, "head")
        with test_engine.connect() as conn:
            plugs = {
                power: conn.execute(
                    text("SELECT plug_in_capable FROM reefer_units WHERE id = :id"), {"id": row}
                ).scalar_one()
                for power, row in units.items()
            }
        assert plugs == {"diesel": None, "electric": True, "hybrid": True}
    finally:
        command.upgrade(cfg, "head")
        with test_engine.begin() as conn:
            truncate(conn, "carriers")


# --- 2208fb77958d: customer profile, contacts, carrier insurances, routing names (D122-D125)


def test_supplement_migration_moves_liability_insurance(test_engine: Engine) -> None:
    from tests.test_registers_db import _carrier, _insert

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    with test_engine.begin() as conn:
        truncate(conn, "routing_preferences, customers, carriers, locations")
    command.downgrade(cfg, "a8a8f66f0125")
    try:
        insured = _carrier(
            test_engine, "Demo Insured Oy", liability_insurance_valid_until="2027-03-31"
        )
        # Created after its insurance ended: the moved period starts on its end day.
        late = _carrier(test_engine, "Demo Late Oy", liability_insurance_valid_until="2020-01-31")
        _carrier(test_engine, "Demo Uninsured Oy")
        own_company = _insert(
            test_engine, "customers", name="Demo Own Oy", country="FI", type="own_company"
        )
        _insert(test_engine, "carriers", type="own", customer_id=own_company)
        with test_engine.begin() as conn:
            conn.execute(
                text("UPDATE carriers SET created_at = '2026-06-15 21:30:00+00' WHERE id = :c"),
                {"c": insured},
            )
        port = _insert(
            test_engine,
            "locations",
            type="port",
            name="Demo Port",
            country="DE",
            timezone="Europe/Berlin",
        )
        crossing = _insert(
            test_engine,
            "locations",
            type="border_crossing",
            name="Demo Crossing",
            country="NO",
            timezone="Europe/Oslo",
        )
        common = {"origin_country": "FI", "priority": 1, "valid_from": "2026-01-01"}
        _insert(
            test_engine,
            "routing_preferences",
            destination_country="DE",
            gateway_location_id=port,
            gateway_location_type="port",
            **common,
        )
        _insert(
            test_engine,
            "routing_preferences",
            destination_country="NO",
            via_location_id=crossing,
            via_location_type="border_crossing",
            **common,
        )
        command.upgrade(cfg, "head")
        with test_engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT carrier_id, type, valid_from, valid_until FROM carrier_insurances"
                    " ORDER BY valid_until"
                )
            ).all()
            routes = conn.execute(
                text(
                    "SELECT destination_country, via_point_id, crossing_location_id"
                    " FROM routing_preferences ORDER BY destination_country"
                )
            ).all()
        # The creation day is taken in UTC (21:30 UTC is already the next day in Helsinki).
        assert [tuple(r) for r in rows] == [
            (late, "liability", date(2020, 1, 31), date(2020, 1, 31)),
            (insured, "liability", date(2026, 6, 15), date(2027, 3, 31)),
        ]
        assert [tuple(r) for r in routes] == [("DE", port, None), ("NO", None, crossing)]
        new_tables = {"contacts", "customer_references", "carrier_insurances"}
        assert new_tables <= set(inspect(test_engine).get_table_names())
        routing = {c["name"] for c in inspect(test_engine).get_columns("routing_preferences")}
        assert {"via_point_id", "crossing_location_id"} <= routing
        assert not {"gateway_location_id", "via_location_id"} & routing

        # The downgrade puts the latest liability period back into the column.
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO carrier_insurances (id, carrier_id, type, valid_from, valid_until)"
                    " VALUES (gen_random_uuid(), :c, 'liability', '2027-04-01', '2028-03-31'),"
                    " (gen_random_uuid(), :c, 'cargo', '2027-01-01', '2029-12-31')"
                ),
                {"c": insured},
            )
        command.downgrade(cfg, "a8a8f66f0125")
        assert not new_tables & set(inspect(test_engine).get_table_names())
        with test_engine.connect() as conn:
            value = conn.execute(
                text("SELECT liability_insurance_valid_until FROM carriers WHERE id = :c"),
                {"c": insured},
            ).scalar()
        assert value == date(2028, 3, 31)
        routing = {c["name"] for c in inspect(test_engine).get_columns("routing_preferences")}
        assert {"gateway_location_id", "via_location_id"} <= routing
        with test_engine.connect() as conn:
            routes = conn.execute(
                text(
                    "SELECT destination_country, gateway_location_id, via_location_id"
                    " FROM routing_preferences ORDER BY destination_country"
                )
            ).all()
        assert [tuple(r) for r in routes] == [("DE", port, None), ("NO", None, crossing)]
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "routing_preferences, customers, carriers, locations")
        command.upgrade(cfg, "head")


ORDER_TABLES = {
    "orders",
    "order_lines",
    "dangerous_goods",
    "temperature_requirements",
    "order_code_counters",
    "audit_log",
    "holds",
}
ORDER_FUNCTIONS = {
    "audit_log_append_only",
    "audit_log_no_truncate",
    "orders_delete_guard",
    "orders_no_truncate",
    "orders_immutable",
    "order_code_counters_grow_only",
    "holds_immutable",
    "holds_order_state_guard",
}
BEFORE_ORDERS = "2208fb77958d"


def _functions(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        names = conn.execute(text("SELECT proname FROM pg_proc")).scalars()
        return ORDER_FUNCTIONS & set(names)


def test_orders_migration_creates_and_removes_tables_triggers_and_columns(
    test_engine: Engine,
) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)  # the downgrade below refuses data
    insp = inspect(test_engine)
    assert set(insp.get_table_names()) >= ORDER_TABLES
    assert _functions(test_engine) == ORDER_FUNCTIONS
    customers = {c["name"] for c in insp.get_columns("customers")}
    assert {"default_delivery_time_type", "po_required", "is_occasional"} <= customers
    # every foreign key to a business table is covered by an index (the user columns are not)
    for table in ORDER_TABLES:
        covered = {i["column_names"][0] for i in insp.get_indexes(table)} | {
            u["column_names"][0] for u in insp.get_unique_constraints(table)
        }
        covered |= set(insp.get_pk_constraint(table)["constrained_columns"])
        for fk in insp.get_foreign_keys(table):
            if fk["referred_table"] != "users":
                assert fk["constrained_columns"][0] in covered, (table, fk["name"])

    command.downgrade(cfg, BEFORE_ORDERS)
    assert not ORDER_TABLES & set(inspect(test_engine).get_table_names())
    assert not _functions(test_engine)
    customers = {c["name"] for c in inspect(test_engine).get_columns("customers")}
    assert not {"default_delivery_time_type", "po_required", "is_occasional"} & customers

    command.upgrade(cfg, "head")  # leave the shared test database migrated
    assert set(inspect(test_engine).get_table_names()) >= ORDER_TABLES


def _clean_order_data(engine: Engine) -> None:
    with engine.begin() as conn:
        truncate(conn, ORDER_CLEANUP)


def _seed_order_rows(engine: Engine) -> tuple[Any, Any]:
    """A customer and a draft order with a line, a dangerous goods row and a temperature row."""
    from tests.test_orders_db import _dg, _line, _order, _temp
    from tests.test_registers_db import _customer

    customer = _customer(engine, "Demo Downgrade Oy")
    order = _order(engine, customer)
    _dg(engine, order, order_line_id=_line(engine, order))
    _temp(engine, order, temp_setpoint_c="4.0")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO order_code_counters (series) VALUES ('FF')"))
    return customer, order


def _refused_downgrade(engine: Engine, cfg: Config, message: str) -> None:
    with pytest.raises(Exception, match=message):
        command.downgrade(cfg, BEFORE_ORDERS)
    # nothing was changed: the order tables are still there
    assert set(inspect(engine).get_table_names()) >= ORDER_TABLES


def test_orders_downgrade_is_possible_with_drafts_and_quotes_only(test_engine: Engine) -> None:
    """Drafts and quotes with their child rows and the counter go with the tables."""
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    try:
        customer, _order_id = _seed_order_rows(test_engine)
        from tests.test_orders_db import _order

        _order(test_engine, customer, status="quote")
        command.downgrade(cfg, BEFORE_ORDERS)
        assert not ORDER_TABLES & set(inspect(test_engine).get_table_names())
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


def test_orders_downgrade_works_on_an_empty_schema(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    try:
        command.downgrade(cfg, BEFORE_ORDERS)
        assert not ORDER_TABLES & set(inspect(test_engine).get_table_names())
    finally:
        command.upgrade(cfg, "head")


def test_orders_downgrade_is_refused_with_a_confirmed_order(test_engine: Engine) -> None:
    from tests.test_orders_db import _order
    from tests.test_registers_db import _customer, _location

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    try:
        customer = _customer(test_engine, "Demo Downgrade Oy")
        _order(test_engine, customer, _location(test_engine), base="open")
        _refused_downgrade(test_engine, cfg, "orders beyond a draft or a quote exist")
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


def test_orders_downgrade_is_refused_with_audit_log_rows(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    try:
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO audit_log (entity_type, entity_id, action, new_value, request_id)"
                    " VALUES ('order', gen_random_uuid(), 'create', '{}'::jsonb,"
                    " gen_random_uuid())"
                )
            )
        _refused_downgrade(test_engine, cfg, "audit_log has rows")
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


def test_the_change_log_downgrade_is_refused_with_departments(test_engine: Engine) -> None:
    """D148: the log is append-only, so its new row types cannot be taken back."""
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    command.downgrade(cfg, "c4d81f6e2b37")  # without such rows it works
    command.upgrade(cfg, "d5a92c7e4f18")
    try:
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO audit_log (entity_type, entity_id, action, new_value, request_id)"
                    " VALUES ('department', gen_random_uuid(), 'create', '{}'::jsonb,"
                    " gen_random_uuid())"
                )
            )
        with pytest.raises(DBAPIError, match="rows of departments or places"):
            command.downgrade(cfg, "c4d81f6e2b37")
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


def test_orders_downgrade_is_refused_with_holds(test_engine: Engine) -> None:
    from tests.test_holds_db import _hold
    from tests.test_registers_db import _customer

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    try:
        customer = _customer(test_engine, "Demo Downgrade Oy")
        _hold(test_engine, None, customer_id=customer, source="system")
        _refused_downgrade(test_engine, cfg, "holds exist")
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


def test_reference_migration_adds_and_removes_the_columns(test_engine: Engine) -> None:
    """D138: the downgrade drops the references and the flags (no orders are needed for it)."""
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")

    def columns(table: str) -> set[str]:
        return {c["name"] for c in inspect(test_engine).get_columns(table)}

    try:
        assert {"pickup_reference", "delivery_reference"} <= columns("orders")
        assert {"requires_pickup_reference", "requires_delivery_reference"} <= columns("locations")
        assert "customer_reference_required" in columns("customers")
        command.downgrade(cfg, "f0973a95e87f")
        assert not {"pickup_reference", "delivery_reference"} & columns("orders")
        assert not {"requires_pickup_reference", "requires_delivery_reference"} & columns(
            "locations"
        )
        assert "customer_reference_required" not in columns("customers")
    finally:
        command.upgrade(cfg, "head")


def test_incoterm_migration_marks_each_derived_payer_by_the_rule_that_gives_it(
    test_engine: Engine,
) -> None:
    """D140: a derived payer becomes 'incoterm' or 'order_rule' only where that rule gives the
    stored payer now; a payer the old freight terms gave against the Incoterm becomes 'manual'."""
    from tests.test_orders_db import _order
    from tests.test_registers_db import _customer

    cfg = _config(test_engine)
    command.downgrade(cfg, "669eaf58aa6d")  # before D140
    try:
        orderer = _customer(test_engine, "Demo Orderer Oy")
        shipper = _customer(test_engine, "Demo Shipper Oy")
        consignee = _customer(test_engine, "Demo Consignee GmbH")
        own = _customer(test_engine, "Demo Own Oy", type="own_company")
        parties: dict[str, Any] = {
            "shipper_customer_id": shipper,
            "consignee_customer_id": consignee,
        }
        cases: dict[str, tuple[Any, dict[str, Any]]] = {
            "dap_shipper": (orderer, {"incoterms": "DAP", "payer_customer_id": shipper}),
            # freight terms came first: DAP + collect derived the consignee
            "dap_collect": (
                orderer,
                {"incoterms": "DAP", "freight_terms": "collect", "payer_customer_id": consignee},
            ),
            "fca_consignee": (orderer, {"incoterms": "FCA", "payer_customer_id": consignee}),
            "fob_orderer": (orderer, {"incoterms": "FOB", "payer_customer_id": orderer}),
            "none_orderer": (orderer, {"payer_customer_id": orderer}),
            "none_collect": (
                orderer,
                {"freight_terms": "collect", "payer_customer_id": consignee},
            ),
            "internal": (own, {"incoterms": "DAP", "payer_customer_id": own}),
            "washing": (
                orderer,
                {"order_type": "washing", "incoterms": "DAP", "payer_customer_id": orderer},
            ),
            "no_payer": (orderer, {"incoterms": "EXW", "payer_customer_id": None}),
            "manual": (
                orderer,
                {"incoterms": "DAP", "payer_customer_id": consignee, "payer_source": "manual"},
            ),
        }
        ids = {
            name: _order(test_engine, customer, **({"payer_source": "derived"} | parties | values))
            for name, (customer, values) in cases.items()
        }

        def sources() -> dict[str, str]:
            with test_engine.connect() as conn:
                rows = conn.execute(text("SELECT id, payer_source FROM orders")).all()
            by_id = {row.id: row.payer_source for row in rows}
            return {name: by_id[order_id] for name, order_id in ids.items()}

        command.upgrade(cfg, "afd52caafc14")
        assert sources() == {
            "dap_shipper": "incoterm",
            "dap_collect": "manual",
            "fca_consignee": "incoterm",
            "fob_orderer": "order_rule",
            "none_orderer": "order_rule",
            "none_collect": "manual",
            "internal": "order_rule",
            "washing": "order_rule",
            "no_payer": "incoterm",
            "manual": "manual",
        }
        with test_engine.connect() as conn:
            code = conn.execute(
                text("SELECT incoterm_code, incoterm_version FROM orders WHERE id = :i"),
                {"i": ids["dap_collect"]},
            ).one()
        assert tuple(code) == ("DAP", "2020")
        columns = {c["name"] for c in inspect(test_engine).get_columns("orders")}
        assert "freight_terms" not in columns

        command.downgrade(cfg, "669eaf58aa6d")
        back = sources()
        assert back["dap_shipper"] == back["internal"] == "derived"
        assert back["manual"] == back["dap_collect"] == "manual"
        with test_engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT incoterms FROM orders WHERE id = :i"), {"i": ids["fca_consignee"]}
                ).scalar_one()
                == "FCA"
            )
    finally:
        _clean_order_data(test_engine)
        command.upgrade(cfg, "head")


def test_department_migration_leaves_existing_orders_as_they_were(test_engine: Engine) -> None:
    """D99, D141, D142: the columns are empty on old rows, only the default of new rows changes,
    and the downgrade brings the old default back."""
    from tests.test_orders_db import _order
    from tests.test_registers_db import _customer, _location

    cfg = _config(test_engine)

    def visibilities() -> list[str]:
        with test_engine.connect() as conn:
            return list(
                conn.execute(
                    text(
                        "SELECT pickup_instruction_visibility || '/' ||"
                        " delivery_instruction_visibility FROM orders ORDER BY created_at"
                    )
                ).scalars()
            )

    command.downgrade(cfg, "afd52caafc14")
    try:
        customer = _customer(test_engine, "Demo Old Oy")
        place = _location(test_engine, "Demo Old Place")
        _order(test_engine, customer)
        old = _order(test_engine, customer, place, base="open", payer_customer_id=customer)
        with test_engine.connect() as conn:
            before = (
                conn.execute(text("SELECT * FROM orders WHERE id = :i"), {"i": old})
                .mappings()
                .one()
            )
        command.upgrade(cfg, BEFORE_TRIPS)  # later revisions add order columns of their own
        with test_engine.connect() as conn:
            after = (
                conn.execute(text("SELECT * FROM orders WHERE id = :i"), {"i": old})
                .mappings()
                .one()
            )
        added = {"department_id", "department_source", "payer_party_customer_id"}
        assert set(after) - set(before) == added
        assert {k: after[k] for k in before} == dict(before)
        assert all(after[k] is None for k in added)
        # an order confirmed without a department can still be updated
        with test_engine.begin() as conn:
            conn.execute(text("UPDATE orders SET note_internal = 'Demo'"))
        _order(test_engine, customer)
        assert visibilities() == ["internal/internal", "internal/internal", "print/print"]
        command.downgrade(cfg, "afd52caafc14")
        assert "departments" not in inspect(test_engine).get_table_names()
        _order(test_engine, customer)
        assert visibilities()[-1] == "internal/internal"
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM locations WHERE name = 'Demo Old Place'"))


def test_the_contact_log_downgrade_is_refused_with_its_rows(test_engine: Engine) -> None:
    """D150: neither a contact's log rows nor its new role can be taken back."""
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_order_data(test_engine)
    with test_engine.begin() as conn:
        conn.execute(text("DELETE FROM contacts"))
    command.downgrade(cfg, "d5a92c7e4f18")  # without such rows it works
    command.upgrade(cfg, "e6c13b8a5f27")
    try:
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "WITH c AS (INSERT INTO customers (name, country) VALUES ('Demo Role Oy', 'FI')"
                    " RETURNING id) INSERT INTO contacts (customer_id, name, role)"
                    " SELECT id, 'Demo Customs Desk', 'customs' FROM c"
                )
            )
        with pytest.raises(DBAPIError, match="contacts have the role customs"):
            command.downgrade(cfg, "d5a92c7e4f18")
        with test_engine.begin() as conn:
            conn.execute(text("DELETE FROM contacts"))
            conn.execute(text("DELETE FROM customers WHERE name = 'Demo Role Oy'"))
            conn.execute(
                text(
                    "INSERT INTO audit_log (entity_type, entity_id, action, new_value, request_id)"
                    " VALUES ('contact', gen_random_uuid(), 'create', '{}'::jsonb,"
                    " gen_random_uuid())"
                )
            )
        with pytest.raises(DBAPIError, match="audit_log has rows of contacts"):
            command.downgrade(cfg, "d5a92c7e4f18")
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


TRIP_TABLES = {
    "trip_code_counters",
    "round_trips",
    "trips",
    "jobs",
    "job_drivers",
    "nodes",
    "legs",
    "leg_trips",
    "order_nodes",
}
BEFORE_TRIPS = "e6c13b8a5f27"
EVENT_TABLES = {"handling_events", "trip_responsibilities", "node_appointments"}
BEFORE_EVENTS = "2c8288fbd26c"
TRAILER_TABLES = {"node_trips", "node_trip_temperatures"}
BEFORE_TRAILERS = "a40171232e09"


def _clean_trips(engine: Engine) -> None:
    with engine.begin() as conn:
        truncate(conn, ", ".join(sorted(TRIP_TABLES)))


def test_trips_migration_creates_and_removes_tables_and_triggers(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    insp = inspect(test_engine)
    assert set(insp.get_table_names()) >= TRIP_TABLES
    # every foreign key to a business table is covered by an index (the user columns are not)
    for table in TRIP_TABLES | EVENT_TABLES | TRAILER_TABLES:
        covered = {i["column_names"][0] for i in insp.get_indexes(table)} | {
            u["column_names"][0] for u in insp.get_unique_constraints(table)
        }
        covered |= set(insp.get_pk_constraint(table)["constrained_columns"][:1])
        for fk in insp.get_foreign_keys(table):
            if fk["referred_table"] != "users":
                assert fk["constrained_columns"][0] in covered, (table, fk["name"])

    with test_engine.begin() as conn:  # a draft trip goes with the tables
        conn.execute(text("INSERT INTO trips DEFAULT VALUES"))
    command.downgrade(cfg, BEFORE_TRIPS)
    assert not TRIP_TABLES & set(inspect(test_engine).get_table_names())
    with test_engine.connect() as conn:
        left = conn.execute(
            text(
                "SELECT count(*) FROM pg_proc WHERE proname IN ('trips_immutable',"
                " 'trips_delete_guard', 'trips_no_truncate', 'nodes_delete_guard',"
                " 'nodes_realised_guard',"
                " 'nodes_no_truncate', 'legs_no_truncate', 'leg_trips_no_truncate',"
                " 'legs_realised_guard', 'leg_trips_realised_guard',"
                " 'trip_code_counters_grow_only')"
            )
        ).scalar()
    assert left == 0
    command.upgrade(cfg, "head")  # leave the shared test database migrated
    assert set(inspect(test_engine).get_table_names()) >= TRIP_TABLES


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("INSERT INTO trips (status) VALUES ('planned')", "trips beyond a draft exist"),
        (
            "INSERT INTO nodes (node_type, actual_arrival_at) VALUES ('loading', now())",
            "realised nodes exist",
        ),
        (
            "WITH n AS (INSERT INTO nodes (node_type) VALUES ('loading'), ('unloading')"
            " RETURNING id, node_type) INSERT INTO legs (from_node_id, to_node_id, actual_km)"
            " SELECT a.id, b.id, 80 FROM n a, n b"
            " WHERE a.node_type = 'loading' AND b.node_type = 'unloading'",
            "realised legs exist",
        ),
        (
            "INSERT INTO jobs (status, price_locked_at, locked_marker)"
            " VALUES ('cancelled', now(), 'own')",
            "confirmed jobs exist",
        ),
    ],
)
def test_the_trips_downgrade_is_refused_with_plans_or_realised_data(
    test_engine: Engine, sql: str, message: str
) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    with test_engine.begin() as conn:
        conn.execute(text(sql))
    try:
        with pytest.raises(DBAPIError, match=message):
            command.downgrade(cfg, BEFORE_TRIPS)
        assert set(inspect(test_engine).get_table_names()) >= TRIP_TABLES
    finally:
        _clean_trips(test_engine)


def test_events_migration_splits_the_tail_lift_and_goes_back(test_engine: Engine) -> None:
    from tests.test_orders_db import _order
    from tests.test_registers_db import _customer, _location

    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    command.downgrade(cfg, BEFORE_EVENTS)
    assert not EVENT_TABLES & set(inspect(test_engine).get_table_names())
    left = {"handling_events", "trip_responsibilities", "node_appointments", "actual_values_stay"}
    assert not [f for f in _functions(test_engine) if f.startswith(tuple(left))]
    customer, place = _customer(test_engine, "Demo Lift Oy"), _location(test_engine)
    orders = {
        # a confirmed order cannot be edited freely, but the split reaches it too
        _order(test_engine, customer, place, base="open", tail_lift=True): True,
        _order(test_engine, customer, tail_lift=True): True,
        _order(test_engine, customer): False,
    }
    try:
        command.upgrade(cfg, "head")
        with test_engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, pickup_tail_lift, delivery_tail_lift, delivery_notice_required"
                    " FROM orders"
                )
            ).all()
        assert {r[0]: r[1:] for r in rows} == {i: (v, v, False) for i, v in orders.items()}
        command.downgrade(cfg, BEFORE_EVENTS)
        with test_engine.connect() as conn:
            back = conn.execute(text("SELECT id, tail_lift FROM orders")).all()
        assert {r[0]: r[1] for r in back} == orders
    finally:
        command.upgrade(cfg, "head")
        _clean_order_data(test_engine)


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "WITH n AS (INSERT INTO nodes (node_type) VALUES ('loading') RETURNING id)"
            " INSERT INTO node_appointments (node_id, channel, created_by)"
            " SELECT n.id, 'phone', :u FROM n",
            "bookings exist",
        ),
        (
            # past the guards and foreign keys: only the row matters here
            "SET LOCAL session_replication_role = replica;"
            " INSERT INTO handling_events (order_id, node_id, trip_id, event_type, occurred_at,"
            " created_by) VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 'iop',"
            " now(), CAST(:u AS uuid))",
            "handling events exist",
        ),
        (
            "WITH t AS (INSERT INTO trips DEFAULT VALUES RETURNING id)"
            " INSERT INTO trip_responsibilities (trip_id, user_id, started_by)"
            " SELECT t.id, :u, :u FROM t",
            "periods of responsibility exist",
        ),
        (
            "WITH t AS (INSERT INTO trips DEFAULT VALUES RETURNING id)"
            " INSERT INTO holds (trip_id, hold_type, category, reason, source, created_by)"
            " SELECT t.id, 'planning', 'customs', 'Demo', 'manual', :u FROM t",
            "holds on trips or jobs exist",
        ),
        (
            "INSERT INTO nodes (node_type, notice_channel) SELECT 'loading', 'call'"
            " WHERE CAST(:u AS uuid) IS NOT NULL",
            "node instructions exist",
        ),
        (
            "WITH c AS (INSERT INTO customers (name, country) VALUES ('Demo Notice Oy', 'FI')"
            " RETURNING id) INSERT INTO orders (customer_id, delivery_tail_lift)"
            " SELECT c.id, true FROM c WHERE CAST(:u AS uuid) IS NOT NULL",
            "separate tail lifts or delivery notices exist",
        ),
        (
            "INSERT INTO locations (type, name, country, timezone, nickname)"
            " SELECT 'depot', 'Demo Depot', 'FI', 'Europe/Helsinki', 'Demo corner'"
            " WHERE CAST(:u AS uuid) IS NOT NULL",
            "place nicknames exist",
        ),
    ],
)
def test_the_events_downgrade_is_refused_with_their_data(
    test_engine: Engine, add_user: Callable[..., User], sql: str, message: str
) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    user = add_user(email=f"downgrade-{uuid.uuid4()}@demo.example.com")
    with test_engine.begin() as conn:
        for statement in sql.split(";"):
            conn.execute(text(statement), {"u": user.id} if ":u" in statement else {})
    try:
        with pytest.raises(DBAPIError, match=message):
            command.downgrade(cfg, BEFORE_EVENTS)
        assert set(inspect(test_engine).get_table_names()) >= EVENT_TABLES
    finally:
        with test_engine.begin() as conn:
            truncate(conn, "holds, trips, nodes, locations, customers, orders")


def test_trailer_migration_creates_and_removes_tables(test_engine: Engine) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    assert set(inspect(test_engine).get_table_names()) >= TRAILER_TABLES
    command.downgrade(cfg, BEFORE_TRAILERS)
    assert not TRAILER_TABLES & set(inspect(test_engine).get_table_names())
    assert "node_appointments_insert_guard" not in _functions(test_engine)
    # a value on the Node does not tell its trailer: it is not guessed
    with test_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO nodes (node_type, parking_spot) VALUES ('loading', 'Row 1')")
        )
    try:
        with pytest.raises(DBAPIError, match="node instructions without a trailer exist"):
            command.upgrade(cfg, "head")
    finally:
        _clean_trips(test_engine)
        command.upgrade(cfg, "head")


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "WITH t AS (INSERT INTO trips DEFAULT VALUES RETURNING id),"
            " n AS (INSERT INTO nodes (node_type) VALUES ('loading') RETURNING id)"
            " INSERT INTO node_trips (node_id, trip_id) SELECT n.id, t.id FROM n, t",
            "trailer instructions exist",
        ),
        (
            "SET LOCAL session_replication_role = replica;"
            " INSERT INTO node_appointments (node_id, channel, created_by, replaces_id) VALUES"
            " (gen_random_uuid(), 'phone', gen_random_uuid(), gen_random_uuid())",
            "moved bookings exist",
        ),
    ],
)
def test_the_trailer_downgrade_is_refused_with_its_data(
    test_engine: Engine, sql: str, message: str
) -> None:
    cfg = _config(test_engine)
    command.upgrade(cfg, "head")
    _clean_trips(test_engine)
    with test_engine.begin() as conn:
        for statement in sql.split(";"):
            conn.execute(text(statement))
    try:
        with pytest.raises(DBAPIError, match=message):
            command.downgrade(cfg, BEFORE_TRAILERS)
        assert set(inspect(test_engine).get_table_names()) >= TRAILER_TABLES
    finally:
        _clean_trips(test_engine)
