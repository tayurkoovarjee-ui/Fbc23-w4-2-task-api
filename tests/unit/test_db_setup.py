"""app/db.py: the engine, the session factory and the per-request session.

None of these tests needs a database. create_engine is swapped for a recorder, and the
session is swapped for a spy, so each test checks what db.py asks for, not what
PostgreSQL does. The real thing is covered in tests/api/test_db_real_session.py.
"""

import pytest
from sqlalchemy import create_engine

from app import db
from app.config import get_settings


@pytest.fixture(autouse=True)
def fresh_caches():
    # get_engine and get_sessionmaker remember their first answer (lru_cache).
    # Clear them before and after, so these tests do not leak into any other test.
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    yield
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()


class SpySession:
    """Stands in for a Session. Records whether it was closed."""

    def __init__(self):
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.closed = True


def test_the_engine_is_built_from_the_database_url_with_the_safe_settings(monkeypatch):
    calls = []
    monkeypatch.setattr(db, "create_engine", lambda url, **options: calls.append((url, options)) or "ENGINE")

    assert db.get_engine() == "ENGINE"

    url, options = calls[0]
    assert url == get_settings().database_url
    assert options["pool_pre_ping"] is True  # dead connections are replaced quietly
    assert options["connect_args"] == {"connect_timeout": 3}  # the health check cannot hang


def test_the_engine_is_built_only_once(monkeypatch):
    calls = []
    monkeypatch.setattr(db, "create_engine", lambda url, **options: calls.append(url) or object())

    first, second = db.get_engine(), db.get_engine()

    assert first is second and len(calls) == 1


def test_the_session_factory_uses_the_engine_and_keeps_objects_after_commit(monkeypatch):
    engine = create_engine("sqlite://")  # never connects until used, and is not used here
    monkeypatch.setattr(db, "get_engine", lambda: engine)

    factory = db.get_sessionmaker()

    assert factory.kw["bind"] is engine
    assert factory.kw["expire_on_commit"] is False
    assert db.get_sessionmaker() is factory  # cached too


def test_get_session_hands_the_route_a_session_and_closes_it_afterwards(monkeypatch):
    spy = SpySession()
    monkeypatch.setattr(db, "get_sessionmaker", lambda: lambda: spy)

    steps = db.get_session()
    assert next(steps) is spy and spy.closed is False  # open while the route runs
    with pytest.raises(StopIteration):
        next(steps)  # the route finished
    assert spy.closed is True


def test_get_session_closes_the_session_even_when_the_route_fails(monkeypatch):
    spy = SpySession()
    monkeypatch.setattr(db, "get_sessionmaker", lambda: lambda: spy)

    steps = db.get_session()
    next(steps)
    with pytest.raises(RuntimeError):
        steps.throw(RuntimeError("the route blew up"))  # FastAPI does this when a route raises

    assert spy.closed is True
