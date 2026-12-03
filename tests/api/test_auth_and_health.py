"""Sign-in and health, against the real database and the real hasher and tokens."""

from app.db import get_session


def test_registering_the_same_email_twice_is_a_409_even_in_a_different_case(client):
    body = {"email": "Same@Example.com", "password": "long-enough"}
    assert client.post("/auth/register", json=body).status_code == 201
    again = {"email": "same@example.com", "password": "long-enough"}
    assert client.post("/auth/register", json=again).status_code == 409


def test_a_wrong_password_and_an_unknown_email_get_the_same_401(client):
    client.post("/auth/register", json={"email": "a@example.com", "password": "long-enough"})
    wrong = client.post("/auth/login", json={"email": "a@example.com", "password": "not-the-one"})
    unknown = client.post("/auth/login", json={"email": "nobody@example.com", "password": "long-enough"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_a_made_up_token_is_a_401(client):
    r = client.get("/tasks", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_health_is_ok_when_the_database_answers(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["database"] == "reachable"


def test_health_is_a_503_when_the_database_does_not_answer(client):
    class DeadSession:
        def execute(self, *args, **kwargs):
            raise ConnectionError("database is down")

    client.app.dependency_overrides[get_session] = lambda: DeadSession()

    r = client.get("/health")

    assert r.status_code == 503
    assert r.json()["database"] == "unreachable"
