import socket
import threading
import time
from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.main import create_app
from db.session import get_session, make_engine
from tests.conftest import make_settings

# psycopg enforces at least 2 seconds; the smallest value keeps the unresponsive case quick.
_CONNECT_TIMEOUT_SECONDS = 2
# Upper bound for a health check against a database that cannot answer. Well above the connect
# timeout, far below psycopg's own default of 130 seconds per attempt (issue #47).
_DEADLINE_SECONDS = 15.0


def test_health_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def _health_with(engine: Engine) -> tuple[int, object, float]:
    """GET /health on an app bound to `engine`, failing (not hanging) past the deadline."""
    factory = sessionmaker(bind=engine)

    def override() -> Iterator[Session]:
        with factory() as session:
            yield session

    application = create_app(make_settings())
    application.dependency_overrides[get_session] = override
    result: list[tuple[int, object]] = []
    errors: list[BaseException] = []

    def call() -> None:
        try:
            response = TestClient(application).get("/health")
            result.append((response.status_code, response.json()))
        except BaseException as exc:  # re-raised in the test thread below
            errors.append(exc)

    # A daemon thread lets the test fail at the deadline even if the driver never returns.
    worker = threading.Thread(target=call, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(_DEADLINE_SECONDS)
    elapsed = time.monotonic() - started
    engine.dispose()
    assert not worker.is_alive(), f"/health did not return within {_DEADLINE_SECONDS} s"
    if errors:
        raise errors[0]
    status, body = result[0]
    return status, body, elapsed


def test_health_database_down() -> None:
    # Port 1 refuses connections, simulating an unreachable database.
    dead = make_engine("postgresql+psycopg://x:x@127.0.0.1:1/x", _CONNECT_TIMEOUT_SECONDS)
    status, body, _ = _health_with(dead)
    assert status == 503
    assert body == {"status": "error", "database": "error"}


def test_health_database_unresponsive_times_out() -> None:
    # A socket that listens but never answers: the TCP handshake completes in the kernel backlog,
    # the PostgreSQL startup reply never comes. Without connect_timeout psycopg would wait 130 s;
    # this is the platform-independent form of the Windows hang in issue #47.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(8)
        port = silent.getsockname()[1]
        engine = make_engine(
            f"postgresql+psycopg://x:x@127.0.0.1:{port}/x", _CONNECT_TIMEOUT_SECONDS
        )
        status, body, elapsed = _health_with(engine)
    assert status == 503
    assert body == {"status": "error", "database": "error"}
    assert elapsed >= _CONNECT_TIMEOUT_SECONDS - 0.5  # the timeout, not an immediate refusal
