"""What the services need from the data layer, written as Protocols.

The SQL classes and the test fakes both satisfy these shapes, so a service never
knows which one it was given.
"""

from collections.abc import Callable
from datetime import date
from typing import Any, Protocol
from uuid import UUID

from app.domain import CreateOutcome, Cursor, NewTask, Ordering, Position, Task, TaskStatus, User


# A Protocol is a list of methods an object must have. Any class with matching
# methods counts, with no inheritance needed. The "..." means "no body here".
class UserRepository(Protocol):
    def add(self, email: str, password_hash: str) -> User: ...

    def get_by_email(self, email: str) -> User | None: ...

    def get_by_id(self, user_id: int) -> User | None: ...


class TaskRepository(Protocol):
    def add(self, user_id: int, new: NewTask) -> Task: ...

    # Every method takes user_id. The data layer never looks at a task without
    # also checking who owns it.
    def get(self, user_id: int, task_id: int) -> Task | None: ...

    def list_for_user(self, user_id: int, status: TaskStatus | None) -> list[Task]: ...

    # NR-1: one page, and the total number of tasks that match the filter.
    def page_for_user(
        self, user_id: int, status: TaskStatus | None, limit: int, offset: int
    ) -> tuple[list[Task], int]: ...

    # Cursor paging: up to `limit` tasks that come after `after` (or from the start when
    # it is None), and whether more remain after them. No total, no offset.
    def page_after(
        self, user_id: int, status: TaskStatus | None, limit: int, after: Cursor | None
    ) -> tuple[list[Task], bool]: ...

    # A screenful of tasks in any of the sort orders, walking forward (tasks after `after`) or
    # backward (tasks before `before`), with an optional text search. Only one of the two
    # positions is given, or neither for the start. Returns up to `limit` tasks, always in the
    # list's own order, and whether more remain in the direction travelled. No total.
    def page_window(
        self,
        user_id: int,
        status: TaskStatus | None,
        search: str,
        ordering: Ordering,
        limit: int,
        after: Position | None,
        before: Position | None,
    ) -> tuple[list[Task], bool]: ...

    # NR-3: a due date before "today" and a status that is not done, oldest due date first.
    def list_overdue(self, user_id: int, today: date) -> list[Task]: ...

    # NR-4: counts for one user. A status with no tasks is still in the dictionary, as 0.
    def count_by_status(self, user_id: int) -> dict[TaskStatus, int]: ...

    def count_overdue(self, user_id: int, today: date) -> int: ...

    # Week 5, IK-2 to IK-5. Create a task for a request that carries an Idempotency-Key, as one
    # all-or-nothing step: the key is claimed, `before_create()` runs (it may raise to refuse the
    # request), the task is made, and the key is saved with a copy of the response. If anything
    # fails, nothing is kept. If the key was already used, no task is made: the answer is the saved
    # one (same `fingerprint`) or a mismatch (different `fingerprint`). Safe when many requests
    # with the same key arrive at the same moment: exactly one of them creates the task.
    def add_once(
        self, user_id: int, key: UUID, fingerprint: str, new: NewTask, before_create: Callable[[], None]
    ) -> CreateOutcome: ...

    # Week 5, UP-2 and UP-3. Change a task as one step that nobody else can interleave with.
    # The task is locked, `check(current)` is called with its latest state (it raises to refuse the
    # update), the changes are applied, and the revision goes up by exactly 1. Returns the task as
    # that update left it, or None if there is no such task for this user.
    def update(
        self, user_id: int, task_id: int, changes: dict[str, Any], check: Callable[[Task], None]
    ) -> Task | None: ...

    def delete(self, user_id: int, task_id: int) -> bool: ...
