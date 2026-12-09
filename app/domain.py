"""Plain data types shared by every layer.

They know nothing about the web framework or the database. That is what lets
the services be tested with fakes.
"""

import enum
from dataclasses import dataclass
from datetime import date, datetime


class TaskStatus(enum.StrEnum):
    # StrEnum: each value is also a normal string, so "done" == TaskStatus.done.
    # Pydantic uses this to reject any status that is not one of these three.
    todo = "todo"
    in_progress = "in_progress"
    done = "done"


# frozen=True makes these read-only after creation. To "change" a task you build
# a new one, which avoids bugs where something edits an object by accident.
@dataclass(frozen=True)
class User:
    id: int
    email: str
    password_hash: str  # the Argon2 hash, never the real password
    created_at: datetime


@dataclass(frozen=True)
class Task:
    id: int
    user_id: int  # the owner. Every query filters on this.
    title: str
    description: str | None  # "| None" means the value is optional
    due_date: date | None
    status: TaskStatus
    created_at: datetime
    updated_at: datetime
    revision: int = 1  # 1 when created, +1 on every successful update (Week 5, UP-2)


@dataclass(frozen=True)
class TaskPage:
    """One page of a task list, plus how many tasks match in total (NR-1)."""

    items: list[Task]
    total: int  # all the tasks that match the filter, not just this page
    limit: int
    offset: int


@dataclass(frozen=True)
class Cursor:
    """A position in the task list: the last task the client has seen.

    The list is ordered by due date (tasks without one last), then id, so these two
    values are enough to say "give me everything after this task"."""

    due_date: date | None
    id: int


@dataclass(frozen=True)
class Ordering:
    """How a list is sorted: a field, and which way. Used for paging by cursor with a sort menu.

    Ties are always broken by id, going the same way, so the order is the same every time.
    Tasks without a due date always come last, whichever way the due date is sorted."""

    field: str  # "created_at", "due_date", "title" or "status"
    descending: bool = False

    @property
    def name(self) -> str:
        return f"{self.field}:{'desc' if self.descending else 'asc'}"


@dataclass(frozen=True)
class Position:
    """A place in a list sorted by some Ordering: the sort value of one task, and its id."""

    value: object  # a datetime, a date, a title or a status text, depending on the Ordering (None: no due date)
    id: int


@dataclass(frozen=True)
class Window:
    """One screenful of a list that can be walked in both directions, by cursor.

    prev_cursor and next_cursor are None when there is nothing before or after this page."""

    items: list[Task]
    prev_cursor: str | None
    next_cursor: str | None


@dataclass(frozen=True)
class CursorPage:
    """One page found by cursor. No total on purpose: counting every row is exactly
    the work this way of paging avoids. next_cursor is None on the last page."""

    items: list[Task]
    limit: int
    next_cursor: str | None


@dataclass(frozen=True)
class TaskSummary:
    """The signed-in user's task counts (NR-4)."""

    todo: int
    in_progress: int
    done: int
    overdue: int  # a due date before today and not done. It overlaps the three above.
    total: int


@dataclass(frozen=True)
class NewTask:
    """What is needed to create a task. No id or timestamps: the database adds them."""

    title: str
    description: str | None = None
    due_date: date | None = None
    status: TaskStatus = TaskStatus.todo  # FR-3: defaults to todo


@dataclass(frozen=True)
class CreateOutcome:
    """The result of a create that carries an Idempotency-Key (Week 5).

    `task` is the task the client should be shown: the new one, or, for a repeat, the snapshot of
    what it was told the first time. `replayed` says this was a repeat. `mismatch` says the key
    had been used with different content, and then there is no task."""

    task: Task | None
    replayed: bool = False
    mismatch: bool = False
