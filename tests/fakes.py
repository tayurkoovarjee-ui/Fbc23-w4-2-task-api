"""In-memory stand-ins for the data layer and the security helpers.

They satisfy the same Protocols as the real classes, so the services cannot tell
the difference. Nothing here touches PostgreSQL.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from app.domain import CreateOutcome, Cursor, NewTask, Ordering, Position, Task, TaskStatus, User
from app.errors import EmailAlreadyRegistered, NotAuthenticated


class FakeUserRepository:
    def __init__(self) -> None:
        # A dictionary stands in for the users table, keyed by email.
        self.users: dict[str, User] = {}
        self._next_id = 1

    def add(self, email: str, password_hash: str) -> User:
        if email in self.users:
            # Mimics the database's unique constraint.
            raise EmailAlreadyRegistered()
        user = User(self._next_id, email, password_hash, datetime.now(UTC))
        self._next_id += 1
        self.users[email] = user
        return user

    def get_by_email(self, email: str) -> User | None:
        return self.users.get(email)

    def get_by_id(self, user_id: int) -> User | None:
        return next((u for u in self.users.values() if u.id == user_id), None)


class FakeTaskRepository:
    def __init__(self) -> None:
        # A dictionary stands in for the tasks table, keyed by id.
        self.tasks: dict[int, Task] = {}
        self._next_id = 1
        # (user_id, key) -> (fingerprint, the task as first answered). Mimics the idempotency_keys table.
        self.keys: dict[tuple[int, UUID], tuple[str, Task]] = {}

    def add(self, user_id: int, new: NewTask) -> Task:
        now = datetime.now(UTC)
        task = Task(self._next_id, user_id, new.title, new.description, new.due_date, new.status, now, now)
        self.tasks[task.id] = task
        self._next_id += 1
        return task

    def get(self, user_id: int, task_id: int) -> Task | None:
        task = self.tasks.get(task_id)
        # Same ownership rule as the SQL version: someone else's task is None.
        return task if task and task.user_id == user_id else None

    def list_for_user(self, user_id: int, status: TaskStatus | None) -> list[Task]:
        mine = [t for t in self.tasks.values() if t.user_id == user_id]
        if status is not None:
            mine = [t for t in mine if t.status == status]
        # Same order as SQL: soonest due date first, no date last.
        return sorted(mine, key=lambda t: (t.due_date is None, t.due_date or t.created_at.date(), t.id))

    def page_for_user(
        self, user_id: int, status: TaskStatus | None, limit: int, offset: int
    ) -> tuple[list[Task], int]:
        # Same two steps as the SQL: filter and order, then cut out the page.
        # The total is counted BEFORE cutting, like the SQL count query.
        matching = self.list_for_user(user_id, status)
        return matching[offset : offset + limit], len(matching)

    def page_after(
        self, user_id: int, status: TaskStatus | None, limit: int, after: Cursor | None
    ) -> tuple[list[Task], bool]:
        # The fake does it the plain way: order everything, drop what comes before the
        # cursor, cut. The SQL version has to do the same with a WHERE clause.
        def position(due: date | None, task_id: int):
            return (due is None, due or date.min, task_id)  # due date, empty last, then id

        mine = [t for t in self.tasks.values() if t.user_id == user_id and (status is None or t.status == status)]
        ordered = sorted(mine, key=lambda t: position(t.due_date, t.id))
        if after is not None:
            ordered = [t for t in ordered if position(t.due_date, t.id) > position(after.due_date, after.id)]
        return ordered[:limit], len(ordered) > limit

    def page_window(
        self,
        user_id: int,
        status: TaskStatus | None,
        search: str,
        ordering: Ordering,
        limit: int,
        after: Position | None,
        before: Position | None,
    ) -> tuple[list[Task], bool]:
        # The plain way: filter, sort the whole list, find the cursor's place by comparing keys,
        # cut. The SQL version does the same with WHERE and ORDER BY.
        rank = {TaskStatus.todo.value: 0, TaskStatus.in_progress.value: 1, TaskStatus.done.value: 2}
        needle = search.strip().casefold()

        class Backwards:  # compares the other way round, for a descending order
            def __init__(self, value):
                self.value = value

            def __lt__(self, other):
                return other.value < self.value

            def __eq__(self, other):
                return self.value == other.value

        def sort_value(value):
            if ordering.field == "due_date":
                return value if value is not None else date.min
            if ordering.field == "title":
                return value.casefold()
            if ordering.field == "status":
                return rank[value]
            return value  # created_at

        def key(value, task_id):
            undated = ordering.field == "due_date" and value is None  # always last, whichever way
            shown = sort_value(value)
            return (undated, Backwards(shown) if ordering.descending else shown, Backwards(task_id) if ordering.descending else task_id)

        def task_key(t: Task):
            value = {"created_at": t.created_at, "due_date": t.due_date, "title": t.title, "status": t.status.value}[ordering.field]
            return key(value, t.id)

        mine = [
            t
            for t in self.tasks.values()
            if t.user_id == user_id
            and (status is None or t.status == status)
            and (not needle or needle in t.title.casefold() or needle in (t.description or "").casefold())
        ]
        ordered = sorted(mine, key=task_key)
        if after is not None:
            ordered = [t for t in ordered if task_key(t) > key(after.value, after.id)]
        if before is not None:
            ordered = [t for t in ordered if task_key(t) < key(before.value, before.id)]
        if before is not None:
            return ordered[-limit:] if limit else [], len(ordered) > limit
        return ordered[:limit], len(ordered) > limit

    def list_overdue(self, user_id: int, today: date) -> list[Task]:
        late = [
            t
            for t in self.tasks.values()
            if t.user_id == user_id and t.due_date is not None and t.due_date < today and t.status != TaskStatus.done
        ]
        return sorted(late, key=lambda t: (t.due_date, t.id))  # most overdue first

    def count_by_status(self, user_id: int) -> dict[TaskStatus, int]:
        mine = [t for t in self.tasks.values() if t.user_id == user_id]
        return {status: sum(1 for t in mine if t.status == status) for status in TaskStatus}

    def count_overdue(self, user_id: int, today: date) -> int:
        return len(self.list_overdue(user_id, today))

    def add_once(
        self, user_id: int, key: UUID, fingerprint: str, new: NewTask, before_create: Callable[[], None]
    ) -> CreateOutcome:
        # One thread at a time, so no race here. The real behaviour is tested on PostgreSQL.
        saved = self.keys.get((user_id, key))
        if saved is not None:
            if saved[0] != fingerprint:
                return CreateOutcome(task=None, mismatch=True)
            return CreateOutcome(task=saved[1], replayed=True)
        before_create()  # may raise: then nothing below runs, so no key is left behind
        task = self.add(user_id, new)
        self.keys[(user_id, key)] = (fingerprint, task)
        return CreateOutcome(task=task)

    def update(
        self, user_id: int, task_id: int, changes: dict[str, Any], check: Callable[[Task], None]
    ) -> Task | None:
        task = self.get(user_id, task_id)
        if task is None:
            return None
        check(task)
        # Tasks are frozen, so build a new one: old values, then the changes on top.
        updated = Task(**{**task.__dict__, **changes, "updated_at": datetime.now(UTC), "revision": task.revision + 1})
        self.tasks[task_id] = updated
        return updated

    def delete(self, user_id: int, task_id: int) -> bool:
        if self.get(user_id, task_id) is None:
            return False
        del self.tasks[task_id]
        return True


class FakeHasher:
    """Not secure on purpose. It makes the tests fast."""

    def hash(self, password: str) -> str:
        return f"hashed:{password}"

    def verify(self, password_hash: str, password: str) -> bool:
        return password_hash == f"hashed:{password}"


class FakeTokens:
    # Token is just the text "token-for-<id>". No signing, no expiry.
    def create(self, user_id: int) -> str:
        return f"token-for-{user_id}"

    def read(self, token: str) -> int:
        if not token.startswith("token-for-"):
            raise NotAuthenticated("Invalid or expired token")
        return int(token.removeprefix("token-for-"))


class FakeClock:
    """A clock that says whatever the test tells it to, and only moves when told.

    It satisfies the same two methods as the real clock (now and today), so the
    service cannot tell the difference.
    """

    def __init__(self, now: datetime | None = None) -> None:
        # A fixed default, so no test depends on the day it is run.
        self._now = now or datetime(2026, 12, 2, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def set(self, now: datetime) -> None:
        self._now = now

    def advance(self, **kwargs) -> None:
        # advance(days=1), advance(seconds=1), and so on.
        self._now += timedelta(**kwargs)
