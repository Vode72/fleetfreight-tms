import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import DEFAULT_DATABASE_CONNECT_TIMEOUT_SECONDS, Settings
from app.main import create_app
from db.models import User
from db.session import get_session, make_engine
from domain.passwords import PasswordService
from domain.roles import Role

DEFAULT_TEST_URL = "postgresql+psycopg://fleetfreight:change-me@127.0.0.1:5432/fleetfreight_test"


def _test_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    name = make_url(url).database or ""
    # Safety guard: tests must never run against a development database.
    if not name.endswith("_test"):
        raise RuntimeError(f"TEST_DATABASE_URL database name must end with '_test', got {name!r}")
    if url == os.environ.get("DATABASE_URL"):
        raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")
    return url


def _ensure_database(url: str) -> None:
    """Create the dedicated test database if it does not exist yet."""
    parsed = make_url(url)
    admin = create_engine(
        parsed.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": DEFAULT_DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": parsed.database}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{parsed.database}"'))
    admin.dispose()


def truncate(conn: Connection, tables: str) -> None:
    """TRUNCATE ... CASCADE for test cleanup, past the TRUNCATE guards of `audit_log` and `orders`.

    Those statement triggers refuse any TRUNCATE that reaches the two tables, also through a
    CASCADE from `users`, `customers` or `locations`. The cleanup runs in a transaction with
    `SET LOCAL session_replication_role = replica`, which skips ordinary triggers. It is the
    narrowest bypass: it needs a superuser (the test database's owner is one, in CI and in the
    Docker setup), lasts only until the transaction ends, cannot leak to other connections and,
    unlike `ALTER TABLE ... DISABLE TRIGGER`, takes no table lock and leaves the schema alone.
    The test database name must end with `_test` (`_test_url`), so this never touches a
    development database. Call it only on a connection inside `engine.begin()`.
    """
    conn.execute(text("SET LOCAL session_replication_role = replica"))
    conn.execute(text(f"TRUNCATE {tables} CASCADE"))


def _migrate(engine: Engine) -> None:
    backend = Path(__file__).parent.parent
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.set_main_option(
        "sqlalchemy.url", engine.url.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    url = _test_url()
    _ensure_database(url)
    engine = make_engine(url)
    _migrate(engine)
    yield engine
    engine.dispose()


CSRF_HEADERS = {"X-Requested-With": "fleetfreight"}
PASSWORD = "correct horse battery staple"


def cheap_passwords() -> PasswordService:
    """Argon2id with minimal cost so tests stay fast (production uses the library defaults)."""
    return PasswordService(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "development",
        "session_cookie_secure": False,  # TestClient talks plain HTTP
    }
    if overrides.get("environment") == "production":
        values["session_cookie_secure"] = True  # startup guard requires it
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture
def make_app(test_engine: Engine) -> Iterator[Callable[..., FastAPI]]:
    """Factory for isolated app instances bound to the test database."""
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override() -> Iterator[Session]:
        with factory() as session:
            yield session

    with test_engine.begin() as conn:
        truncate(conn, "users")

    def build(**settings: object) -> FastAPI:
        application = create_app(make_settings(**settings))
        application.state.password_service = cheap_passwords()
        application.dependency_overrides[get_session] = override
        return application

    yield build


@pytest.fixture
def app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Client that sends the CSRF header by default."""
    with TestClient(app, headers=CSRF_HEADERS) as c:
        yield c


@pytest.fixture
def add_user(test_engine: Engine) -> Callable[..., User]:
    def add(
        email: str = "planner@demo.example.com",
        password: str = PASSWORD,
        role: Role = Role.PLANNER,
        is_active: bool = True,
    ) -> User:
        with sessionmaker(bind=test_engine, expire_on_commit=False)() as session:
            user = User(
                email=email,
                password_hash=cheap_passwords().hash(password),
                role=role.value,
                is_active=is_active,
            )
            session.add(user)
            session.commit()
            return user

    return add


REGISTER_TABLES = (
    "audit_log, order_code_counters, trip_code_counters, order_nodes, leg_trips, legs, job_drivers,"
    " node_trip_temperatures, node_trips,"
    " handling_events, trip_responsibilities, node_appointments,"
    " jobs, trips, round_trips, nodes, risk_areas, cargo_crime_counts, cargo_crime_reports,"
    " routing_preferences, ltl_linehauls,"
    " line_departure_calls, line_departures, line_schedule_calls, line_schedules,"
    " line_route_stops, line_routes, vessel_adr_classes, vessels, line_operators,"
    " equipment_qualifications, compartments, reefer_evaporators, reefer_units, load_units,"
    " dollies, trucks, driver_qualifications, drivers, carrier_rates, carriers, locations,"
    " customers, departments"  # departments reaches users too: use before creating any
)


@pytest.fixture
def clean_registers(test_engine: Engine) -> Iterator[None]:
    """Empty the register and fleet tables (2B-1, 2B-2); the shared test database is reused."""
    with test_engine.begin() as conn:
        truncate(conn, REGISTER_TABLES)
    yield


REFERENCE_TABLES = (
    "road_restriction_windows, road_restrictions, public_holidays, country_rules, countries"
)


@pytest.fixture
def clean_reference(test_engine: Engine) -> Iterator[None]:
    """Empty the reference data tables (2B-3a); the shared test database is reused."""
    with test_engine.begin() as conn:
        truncate(conn, REFERENCE_TABLES)
    yield


# Before the pickup day of the order tests' example: an order's findings must not depend on the
# day the tests run.
ORDER_NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _order_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    started = datetime.now(UTC)
    monkeypatch.setattr("app.orders.router._now", lambda: ORDER_NOW + (datetime.now(UTC) - started))
