import pytest
from pydantic import ValidationError

from tests.conftest import make_settings


def test_database_connect_timeout_defaults_to_five_seconds() -> None:
    assert make_settings().database_connect_timeout_seconds == 5


@pytest.mark.parametrize("value", [0, 1, 61])
def test_database_connect_timeout_is_bounded(value: int) -> None:
    # psycopg treats 0 as "no limit" (130 s per attempt) and raises anything below 2 to 2.
    with pytest.raises(ValidationError):
        make_settings(database_connect_timeout_seconds=value)


def test_database_connect_timeout_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    monkeypatch.setenv("DATABASE_CONNECT_TIMEOUT_SECONDS", "10")
    assert Settings(_env_file=None).database_connect_timeout_seconds == 10


def test_engine_passes_the_connect_timeout_to_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    from db.session import make_engine

    engine = make_engine("postgresql+psycopg://x:x@127.0.0.1:1/x", 7)
    seen: dict[str, object] = {}

    class _Stop(Exception):
        pass

    def fake_connect(*args: object, **kwargs: object) -> None:
        seen.update(kwargs)
        raise _Stop

    monkeypatch.setattr(engine.dialect.loaded_dbapi, "connect", fake_connect)
    try:
        with pytest.raises(_Stop):
            engine.connect()
    finally:
        engine.dispose()
    assert seen["connect_timeout"] == 7
