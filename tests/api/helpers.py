"""Small helpers so each API test reads as the story it tells."""

from contextlib import contextmanager
import uuid
from datetime import datetime, timedelta

from tests.fakes import FakeClock

TODAY = FakeClock().today()  # 2026-12-02


def day(offset: int) -> str:
    """A date as the API wants it, relative to the fake today. day(-1) is yesterday."""
    return (TODAY + timedelta(days=offset)).isoformat()


def sign_in(client, email: str = "a@example.com") -> dict:
    """Register a user, sign in, and return the header that goes on later requests."""
    client.post("/auth/register", json={"email": email, "password": "long-enough"})
    token = client.post("/auth/login", json={"email": email, "password": "long-enough"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def new_key() -> str:
    """A fresh Idempotency-Key. Every genuinely new task carries a new one (Week 5, IK-1)."""
    return str(uuid.uuid4())


def with_key(headers: dict, key: str | None = None) -> dict:
    """The sign-in header plus an Idempotency-Key, which creating a task now needs."""
    return {**headers, "Idempotency-Key": key or new_key()}


def add_task(client, headers: dict, title: str, **fields) -> dict:
    r = client.post("/tasks", json={"title": title, **fields}, headers=with_key(headers))
    assert r.status_code == 201, r.text
    return r.json()


@contextmanager
def clock_at(clock: FakeClock, when: datetime):
    """Run a block with the clock set back (or forward), then put it where it was.

    The API refuses new tasks with a past due date, so the way to get an overdue
    task is the way it happens in real life: create it while its date is still in
    the future, then let time pass.
    """
    before = clock.now()
    clock.set(when)
    try:
        yield
    finally:
        clock.set(before)


def long_ago(clock: FakeClock) -> datetime:
    """A moment well before the fake today, to create tasks that are overdue by now."""
    return clock.now() - timedelta(days=30)
