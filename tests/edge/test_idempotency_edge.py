"""The edge of the Week 5 endpoints (headers, validation, error shape), with the fakes swapped in."""

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost:5432/unused")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-123")

import uuid

import pytest
from fastapi.testclient import TestClient

from app.dependencies import (
    get_clock,
    get_password_hasher,
    get_task_repository,
    get_token_service,
    get_user_repository,
)
from app.main import create_app
from tests.fakes import FakeClock, FakeHasher, FakeTaskRepository, FakeTokens, FakeUserRepository


@pytest.fixture
def setup():
    app = create_app()
    users, tasks = FakeUserRepository(), FakeTaskRepository()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_task_repository] = lambda: tasks
    app.dependency_overrides[get_password_hasher] = lambda: FakeHasher()
    app.dependency_overrides[get_token_service] = lambda: FakeTokens()
    app.dependency_overrides[get_clock] = lambda: FakeClock()
    client = TestClient(app)
    client.post("/auth/register", json={"email": "a@example.com", "password": "long-enough"})
    token = client.post("/auth/login", json={"email": "a@example.com", "password": "long-enough"}).json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}, tasks


def test_no_header_is_a_400_with_a_clear_message_and_nothing_is_created(setup):
    client, h, repo = setup
    r = client.post("/tasks", json={"title": "x"}, headers=h)
    assert r.status_code == 400
    assert r.json() == {"message": "The Idempotency-Key header is required (send a UUID)"}
    assert repo.tasks == {}


@pytest.mark.parametrize("bad", ["", "   ", "abc", "1234", "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz"])
def test_a_header_that_is_not_a_uuid_is_a_400(setup, bad):
    client, h, repo = setup
    r = client.post("/tasks", json={"title": "x"}, headers={**h, "Idempotency-Key": bad})
    assert r.status_code == 400
    assert r.json() == {"message": "The Idempotency-Key header must be a valid UUID"}
    assert repo.tasks == {} and repo.keys == {}


def test_the_key_is_checked_even_when_the_body_is_also_wrong(setup):
    client, h, _ = setup
    assert client.post("/tasks", json={"title": ""}, headers=h).status_code == 400


def test_not_signed_in_is_still_a_401_first(setup):
    client, _, _ = setup
    assert client.post("/tasks", json={"title": "x"}, headers={"Idempotency-Key": str(uuid.uuid4())}).status_code == 401


def test_a_repeat_is_a_201_with_the_same_body_and_location(setup):
    client, h, repo = setup
    headers = {**h, "Idempotency-Key": str(uuid.uuid4())}
    first = client.post("/tasks", json={"title": "x"}, headers=headers)
    again = client.post("/tasks", json={"title": "x"}, headers=headers)
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json() and first.headers["location"] == again.headers["location"]
    assert len(repo.tasks) == 1


def test_a_different_body_with_a_used_key_is_a_422(setup):
    client, h, _ = setup
    headers = {**h, "Idempotency-Key": str(uuid.uuid4())}
    client.post("/tasks", json={"title": "x"}, headers=headers)
    r = client.post("/tasks", json={"title": "y"}, headers=headers)
    assert r.status_code == 422 and "different content" in r.json()["message"]


@pytest.mark.parametrize("body", [{}, {"expected_revision": 1}])
def test_an_update_with_nothing_to_change_is_a_400_that_names_the_problem(setup, body):
    client, h, _ = setup
    task = client.post("/tasks", json={"title": "x"}, headers={**h, "Idempotency-Key": str(uuid.uuid4())}).json()
    r = client.patch(f"/tasks/{task['id']}", json=body, headers=h)
    assert r.status_code == 400 and r.json()["message"] == "Validation failed"
    assert "at least one" in r.json()["errors"][0]["message"]


def test_a_stale_expected_revision_is_a_409_through_the_api(setup):
    client, h, _ = setup
    task = client.post("/tasks", json={"title": "x"}, headers={**h, "Idempotency-Key": str(uuid.uuid4())}).json()
    assert client.patch(f"/tasks/{task['id']}", json={"title": "y", "expected_revision": 1}, headers=h).json()["revision"] == 2
    r = client.patch(f"/tasks/{task['id']}", json={"title": "z", "expected_revision": 1}, headers=h)
    assert r.status_code == 409 and r.json() == {"message": "The task has changed since the revision you sent"}
