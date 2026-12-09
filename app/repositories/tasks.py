from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, delete, func, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.domain import CreateOutcome, Cursor, NewTask, Ordering, Position, Task, TaskStatus
from app.models import IdempotencyKeyRow, TaskRow

# How long a used key is remembered (decision record 0008). After this it is as if it was never used.
KEY_LIFETIME = timedelta(hours=24)


# Status sorts in this order (not alphabetically), the same as the status menu on the page.
_STATUS_RANK = {TaskStatus.todo.value: 0, TaskStatus.in_progress.value: 1, TaskStatus.done.value: 2}


def _sort_key(field: str, x):
    """The value a list is sorted by. x is a column, or a plain value to compare a column with.
    Title ignores upper and lower case, and status sorts by rank. Both sides of every
    comparison go through the same database functions, so the order and the comparison agree."""
    if field == "title":
        return func.lower(x)
    if field == "status":
        return case(_STATUS_RANK, value=x, else_=len(_STATUS_RANK))
    return x


_SORT_COLUMNS = {
    "created_at": TaskRow.created_at,
    "due_date": TaskRow.due_date,
    "title": TaskRow.title,
    "status": TaskRow.status,
}


def _to_task(row: TaskRow) -> Task:
    return Task(
        id=row.id,
        user_id=row.user_id,
        title=row.title,
        description=row.description,
        due_date=row.due_date,
        status=TaskStatus(row.status),  # the database stores text, the app uses the enum
        created_at=row.created_at,
        updated_at=row.updated_at,
        revision=row.revision,
    )


def _snapshot(task: Task) -> dict:
    """A task as JSON, to be saved with its Idempotency-Key and shown again on a repeat."""
    return {
        "id": task.id,
        "user_id": task.user_id,
        "title": task.title,
        "description": task.description,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "status": task.status.value,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
        "revision": task.revision,
    }


def _from_snapshot(data: dict) -> Task:
    return Task(
        id=data["id"],
        user_id=data["user_id"],
        title=data["title"],
        description=data["description"],
        due_date=date.fromisoformat(data["due_date"]) if data["due_date"] else None,
        status=TaskStatus(data["status"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        revision=data["revision"],
    )


class SqlTaskRepository:
    """Every query filters on user_id, so one user can never reach another's rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, user_id: int, new: NewTask) -> Task:
        row = TaskRow(
            user_id=user_id,
            title=new.title,
            description=new.description,
            due_date=new.due_date,
            status=new.status.value,
        )
        self._session.add(row)
        self._session.commit()
        self._session.refresh(row)  # pick up the id and timestamps from the database
        return _to_task(row)

    def get(self, user_id: int, task_id: int) -> Task | None:
        row = self._find(user_id, task_id)
        return _to_task(row) if row else None

    def list_for_user(self, user_id: int, status: TaskStatus | None) -> list[Task]:
        query = select(TaskRow).where(TaskRow.user_id == user_id)
        if status is not None:
            query = query.where(TaskRow.status == status.value)
        # Soonest due date first (FR-4). Tasks with no date go last.
        # id breaks ties, so the order is the same every time.
        query = query.order_by(TaskRow.due_date.asc().nulls_last(), TaskRow.id.asc())
        return [_to_task(row) for row in self._session.scalars(query)]

    def page_for_user(
        self, user_id: int, status: TaskStatus | None, limit: int, offset: int
    ) -> tuple[list[Task], int]:
        where = [TaskRow.user_id == user_id]
        if status is not None:
            where.append(TaskRow.status == status.value)
        # The total uses the same conditions as the page, so a filter shrinks both.
        total = self._session.scalar(select(func.count()).select_from(TaskRow).where(*where)) or 0
        # Same order as list_for_user. The id tie-break matters here: without it,
        # tasks with the same due date could swap places between two page requests.
        query = (
            select(TaskRow)
            .where(*where)
            .order_by(TaskRow.due_date.asc().nulls_last(), TaskRow.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return [_to_task(row) for row in self._session.scalars(query)], total

    def page_after(
        self, user_id: int, status: TaskStatus | None, limit: int, after: Cursor | None
    ) -> tuple[list[Task], bool]:
        where = [TaskRow.user_id == user_id]
        if status is not None:
            where.append(TaskRow.status == status.value)
        # Ask for one row more than the page holds: if it comes back there is a next page,
        # and no count query is needed.
        wanted = limit + 1
        tasks: list[Task] = []

        # Step 1: the tasks WITH a due date, in order (soonest first, then id).
        # Skipped when the cursor already sits among the undated tasks, which come last.
        # (due_date, id) > (x, y) compares the pair, so the database can jump straight to
        # that place in the (user_id, due_date, id) index. Written as one OR condition
        # instead, it would read every index entry from the start and filter them one by one.
        if after is None or after.due_date is not None:
            dated = [*where, TaskRow.due_date.is_not(None)]
            if after is not None:
                dated.append(tuple_(TaskRow.due_date, TaskRow.id) > tuple_(after.due_date, after.id))
            query = select(TaskRow).where(*dated).order_by(TaskRow.due_date.asc(), TaskRow.id.asc()).limit(wanted)
            tasks = [_to_task(row) for row in self._session.scalars(query)]

        # Step 2: only if the page is not full yet, carry on into the undated tasks, by id.
        if len(tasks) < wanted:
            undated = [*where, TaskRow.due_date.is_(None)]
            if after is not None and after.due_date is None:
                undated.append(TaskRow.id > after.id)
            query = select(TaskRow).where(*undated).order_by(TaskRow.id.asc()).limit(wanted - len(tasks))
            tasks += [_to_task(row) for row in self._session.scalars(query)]

        return tasks[:limit], len(tasks) > limit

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
        where = [TaskRow.user_id == user_id]
        if status is not None:
            where.append(TaskRow.status == status.value)
        if search.strip():
            # icontains is a case-insensitive "contains". autoescape stops a % or _ typed
            # in the box from acting as a wildcard.
            where.append(
                TaskRow.title.icontains(search.strip(), autoescape=True)
                | TaskRow.description.icontains(search.strip(), autoescape=True)
            )

        backward = before is not None
        position = before if backward else after
        # Going backward is the same query with the direction flipped, then the rows turned around.
        descending = ordering.descending != backward
        wanted = limit + 1
        field = ordering.field
        column = _SORT_COLUMNS[field]

        # The list is in one or two parts, in this order. Tasks without a due date are a part of
        # their own because they always come last and cannot be compared with "<" or ">".
        parts = ["dated", "undated"] if field == "due_date" else ["all"]
        if backward:
            parts.reverse()
        cursor_part = None
        if position is not None:
            cursor_part = "undated" if field == "due_date" and position.value is None else (
                "dated" if field == "due_date" else "all"
            )

        tasks: list[Task] = []
        for part in parts:
            if len(tasks) >= wanted:
                break
            conditions = list(where)
            if part == "dated":
                conditions.append(TaskRow.due_date.is_not(None))
            elif part == "undated":
                conditions.append(TaskRow.due_date.is_(None))

            if position is not None:
                # Where this part sits compared with the cursor's part, in the list's own order.
                order = ["dated", "undated"] if field == "due_date" else ["all"]
                relation = order.index(part) - order.index(cursor_part)
                if (relation < 0) != backward and relation != 0:
                    continue  # this part is entirely on the wrong side of the cursor
                if relation == 0:
                    if part == "undated":
                        conditions.append(TaskRow.id < position.id if descending else TaskRow.id > position.id)
                    else:
                        here = tuple_(_sort_key(field, column), TaskRow.id)
                        there = tuple_(_sort_key(field, literal(position.value, column.type)), position.id)
                        conditions.append(here < there if descending else here > there)

            if part == "undated":
                ordered = [TaskRow.id.desc() if descending else TaskRow.id.asc()]
            else:
                key = _sort_key(field, column)
                ordered = [key.desc(), TaskRow.id.desc()] if descending else [key.asc(), TaskRow.id.asc()]
            query = select(TaskRow).where(*conditions).order_by(*ordered).limit(wanted - len(tasks))
            tasks += [_to_task(row) for row in self._session.scalars(query)]

        more = len(tasks) > limit
        tasks = tasks[:limit]
        if backward:
            tasks.reverse()
        return tasks, more

    def list_overdue(self, user_id: int, today: date) -> list[Task]:
        # "due_date < today" is never true for a NULL date, so undated tasks are left out.
        query = (
            select(TaskRow)
            .where(*self._overdue_conditions(user_id, today))
            .order_by(TaskRow.due_date.asc(), TaskRow.id.asc())  # most overdue first
        )
        return [_to_task(row) for row in self._session.scalars(query)]

    def count_by_status(self, user_id: int) -> dict[TaskStatus, int]:
        rows = self._session.execute(
            select(TaskRow.status, func.count()).where(TaskRow.user_id == user_id).group_by(TaskRow.status)
        )
        counts = {status: 0 for status in TaskStatus}  # statuses with no tasks stay at 0
        for status, number in rows:
            counts[TaskStatus(status)] = number
        return counts

    def count_overdue(self, user_id: int, today: date) -> int:
        query = select(func.count()).select_from(TaskRow).where(*self._overdue_conditions(user_id, today))
        return self._session.scalar(query) or 0

    @staticmethod
    def _overdue_conditions(user_id: int, today: date) -> list:
        # One definition of "overdue", used by the list and the count, so they cannot disagree.
        return [
            TaskRow.user_id == user_id,
            TaskRow.due_date < today,
            TaskRow.status != TaskStatus.done.value,
        ]

    def add_once(
        self, user_id: int, key: UUID, fingerprint: str, new: NewTask, before_create: Callable[[], None]
    ) -> CreateOutcome:
        # NOT PROTECTED. Looks the key up first, and saves it after the task is made. It reads
        # correctly one request at a time, and it is wrong when two arrive together.
        session = self._session
        session.execute(  # expired keys count as unused (a feature, not the protection)
            delete(IdempotencyKeyRow).where(
                IdempotencyKeyRow.user_id == user_id,
                IdempotencyKeyRow.key == key,
                IdempotencyKeyRow.created_at < func.now() - KEY_LIFETIME,
            )
        )
        saved = session.execute(
            select(IdempotencyKeyRow.fingerprint, IdempotencyKeyRow.response).where(
                IdempotencyKeyRow.user_id == user_id, IdempotencyKeyRow.key == key
            )
        ).first()
        if saved is not None:
            if saved.fingerprint != fingerprint:
                return CreateOutcome(task=None, mismatch=True)
            return CreateOutcome(task=_from_snapshot(saved.response), replayed=True)
        before_create()
        task = self.add(user_id, new)  # commits the task
        session.add(
            IdempotencyKeyRow(
                user_id=user_id, key=key, fingerprint=fingerprint, status_code=201, response=_snapshot(task)
            )
        )
        session.commit()  # a second commit: the task and the key are saved separately
        return CreateOutcome(task=task)

    def update(
        self, user_id: int, task_id: int, changes: dict[str, Any], check: Callable[[Task], None]
    ) -> Task | None:
        # NOT PROTECTED. Reads the task, works out the new revision in Python, and writes it back.
        # Two requests can read the same revision and both write the same next one.
        row = self._find(user_id, task_id)
        if row is None:
            return None
        check(_to_task(row))
        for field, value in changes.items():
            setattr(row, field, value.value if isinstance(value, TaskStatus) else value)
        row.revision = row.revision + 1
        self._session.commit()
        self._session.refresh(row)
        return _to_task(row)

    def delete(self, user_id: int, task_id: int) -> bool:
        # The user_id condition means someone else's task simply matches nothing.
        result = self._session.execute(
            delete(TaskRow).where(TaskRow.id == task_id, TaskRow.user_id == user_id)
        )
        self._session.commit()
        return result.rowcount > 0  # True if a row was deleted

    def _find(self, user_id: int, task_id: int) -> TaskRow | None:
        # Shared by get and update. Matching on BOTH id and owner is the
        # ownership check (FR-5): another user's task comes back as None.
        return self._session.scalars(
            select(TaskRow).where(TaskRow.id == task_id, TaskRow.user_id == user_id)
        ).first()
