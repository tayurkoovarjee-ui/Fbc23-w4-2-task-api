"""Setup for the API tests: the real app, talking to a real PostgreSQL database.

Which database comes from TEST_DATABASE_URL. It must be a database made only for
tests, because every test starts by emptying its tables. The README explains how
to get one, and the Docker build starts its own.
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.db import get_session
from app.dependencies import get_clock
from app.main import create_app
from app.models import Base
from tests.fakes import FakeClock


@pytest.fixture(scope="session")
def engine():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        # A failure, not a skip. A skipped test looks like a pass, and a build
        # that quietly skipped its API tests would be lying.
        pytest.fail("TEST_DATABASE_URL is not set. See 'Run the tests' in the README.", pytrace=False)
    database = make_url(url).database or ""
    if "test" not in database:
        # Every test empties the tables. Never let that happen to a real database.
        pytest.fail(f"Refusing to use database '{database}': its name must contain 'test'.", pytrace=False)

    engine = create_engine(url)
    # Build the tables from the models, fresh, once per run.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def clock():
    return FakeClock()  # 2026-12-02, 12:00 UTC


@pytest.fixture
def client(engine, clock):
    # Every test starts from empty tables, so no test depends on another one
    # having run first, and a second run behaves like the first.
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users, tasks RESTART IDENTITY CASCADE"))

    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def session_for_the_test_database():
        with sessions() as session:
            yield session

    app = create_app()
    # The real routes, services and SQL repositories. Only two things are swapped:
    # the database the sessions point at, and the clock.
    app.dependency_overrides[get_session] = session_for_the_test_database
    app.dependency_overrides[get_clock] = lambda: clock
    return TestClient(app)
