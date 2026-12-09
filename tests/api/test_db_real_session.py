"""app/db.py against the real test database: the engine, the factory and get_session
all run for real, the way they do when the app starts.

The other API tests replace get_session with their own, so without this file the real
one would never run in the test suite. TEST_DATABASE_URL is the same database they use.
"""

import os
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app import db


@pytest.fixture
def real_db(monkeypatch, engine):
    # "engine" is the session fixture from conftest. Asking for it runs its safety check
    # (the database name must contain "test") before this test touches anything.
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setattr(db, "get_settings", lambda: SimpleNamespace(database_url=url))
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    yield
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()


def test_get_session_gives_a_working_session_on_the_real_database(real_db):
    steps = db.get_session()
    session = next(steps)
    try:
        assert session.execute(text("select 1")).scalar() == 1
    finally:
        steps.close()


def test_the_real_engine_points_at_the_test_database(real_db):
    engine = db.get_engine()
    assert str(engine.url.database).endswith("test")  # it is pointed at the test database, not another one
