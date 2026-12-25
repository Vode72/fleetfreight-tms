from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DEFAULT_DATABASE_CONNECT_TIMEOUT_SECONDS, get_settings


class Base(DeclarativeBase):
    """Declarative base for ORM models (see db/models.py)."""


def make_engine(
    url: str, connect_timeout_seconds: int = DEFAULT_DATABASE_CONNECT_TIMEOUT_SECONDS
) -> Engine:
    # pool_pre_ping drops dead connections instead of failing the next request. connect_timeout
    # bounds each connection attempt, so an unreachable database fails fast instead of stalling.
    # hide_parameters keeps the values (names, phone numbers) out of error messages and logs.
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": connect_timeout_seconds},
    )


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = make_engine(settings.database_url, settings.database_connect_timeout_seconds)
    return _engine


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a session bound to the configured engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with _session_factory() as session:
        yield session
