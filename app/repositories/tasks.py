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

    # ======================================================================================
    # IDEMPOTENT CREATE  (IK-2 to IK-5)            <- the part to explain when presenting
    #
    # THE PROBLEM: the same create request can arrive twice (a retry after a dropped
    # connection), and the two copies can even arrive at the same moment. Only one task
    # may be made.
    #
    # THE BUG THIS REPLACES: look the key up -> "not used" -> make the task -> save the key.
    # Two requests can both look before either has saved, both see "not used", and both make
    # a task. The gap between the look and the save is the whole bug.
    #
    # THE FIX, in four steps (each one is marked below):
    #   1. CLAIM the key first, with one statement that cannot be beaten (INSERT ... ON
    #      CONFLICT DO NOTHING on the primary key (user_id, key)).
    #   2. If we did not get it, someone else has it: read their saved answer and return that.
    #   3. If we got it, make the task.
    #   4. Save the answer with the key and COMMIT once, so task and key appear together.
    #
    # WHY IT IS SAFE: the database only allows one row per (user_id, key). A second request
    # claiming the same key WAITS until the first one finishes. Then it either finds the
    # finished row (the first committed) or gets the key itself (the first rolled back).
    # ======================================================================================
    def add_once(
        self, user_id: int, key: UUID, fingerprint: str, new: NewTask, before_create: Callable[[], None]
    ) -> CreateOutcome:
        session = self._session
        # Two requests with the same key can arrive at the same moment, and so can a repeat that
        # arrives just as the first attempt is rolling back. The loop is for the rare case where
        # the saved row disappears between two steps (see below). It almost never goes round twice.
        for _ in range(3):
            try:
                # (0) EXPIRY. Not part of the race fix, it is the 24 hour rule. A key older than its
                # lifetime counts as unused. Removing it here, in the same
                # transaction as the rest, means there is no clean-up job to run.
                session.execute(
                    delete(IdempotencyKeyRow).where(
                        IdempotencyKeyRow.user_id == user_id,
                        IdempotencyKeyRow.key == key,
                        IdempotencyKeyRow.created_at < func.now() - KEY_LIFETIME,
                    )
                )
                # (1) CLAIM THE KEY. This single statement is what makes the whole thing safe. The primary
                # key (user_id, key) lets only one row exist. If another transaction is claiming the
                # same key right now, this statement WAITS until that one commits (then it inserts
                # nothing) or rolls back (then it inserts). Checking first and inserting after would
                # leave a gap where two requests both see "unused".
                # What the pieces mean: values(...) is the row we want to own. on_conflict_do_nothing()
                # means "if (user_id, key) already exists, do not fail and do not change it". returning()
                # gives us a row back only if WE inserted, so `claimed` is None when someone else owns it.
                # response={} is a placeholder, filled in at step 4 before we commit.
                claimed = session.execute(
                    pg_insert(IdempotencyKeyRow)
                    .values(user_id=user_id, key=key, fingerprint=fingerprint, status_code=201, response={})
                    .on_conflict_do_nothing()
                    .returning(IdempotencyKeyRow.key)
                ).first()

                if claimed is None:
                    # (2) NOT OURS. Someone else already made this key. Read what they saved. This is a new statement,
                    # so it sees their committed row.
                    # Two outcomes: same fingerprint = the same request again, so give the old answer back (IK-2).
                    # Different fingerprint = same key, other content, so refuse it (IK-3, becomes a 422).
                    saved = session.execute(
                        select(IdempotencyKeyRow.fingerprint, IdempotencyKeyRow.response).where(
                            IdempotencyKeyRow.user_id == user_id, IdempotencyKeyRow.key == key
                        )
                    ).first()
                    session.rollback()  # nothing to keep; ends the transaction
                    if saved is None:
                        continue  # it was removed (expired) in the meantime: try again from the top
                    if saved.fingerprint != fingerprint:
                        return CreateOutcome(task=None, mismatch=True)
                    return CreateOutcome(task=_from_snapshot(saved.response), replayed=True)

                # (3) OURS. We own the key, so we are the only request that may make this task. Anything that
                # goes wrong from here rolls the claim back too (IK-5), because the claim is not committed yet.
                # before_create() is the due date rule from the service. If it raises, nothing is saved,
                # so a refused request does not use up the key and the client can fix it and retry.
                before_create()
                row = TaskRow(
                    user_id=user_id,
                    title=new.title,
                    description=new.description,
                    due_date=new.due_date,
                    status=new.status.value,
                )
                session.add(row)
                session.flush()
                session.refresh(row)  # the id, the timestamps and revision 1, from the database
                task = _to_task(row)
                # (4) SAVE THE ANSWER WITH THE KEY. A copy of the response, so a repeat gets the ORIGINAL answer
                # (same id, same revision) even if the task has been changed since (test C-2).
                session.execute(
                    IdempotencyKeyRow.__table__.update()
                    .where(IdempotencyKeyRow.user_id == user_id, IdempotencyKeyRow.key == key)
                    .values(response=_snapshot(task))
                )
                # ONE commit for everything. The key row and the task row become visible to other requests at
                # the same instant. There is no moment where the key exists without the task, or the task
                # without the key (the second commit in the unprotected version is exactly that gap).
                session.commit()
                return CreateOutcome(task=task)
            except BaseException:
                # ANY failure (a refused request, a database error) undoes the claim and the task together.
                # That is test C-7: a create that fails part way leaves no task and no key.
                session.rollback()
                raise
        raise RuntimeError("could not settle an Idempotency-Key after 3 tries")  # pragma: no cover

    # ======================================================================================
    # SAFE UPDATE  (UP-2, UP-3, UP-4)              <- the part to explain when presenting
    #
    # THE PROBLEM: two requests change the same task at the same moment. If each one reads
    # the task, works out the new values and writes them back, the second write silently
    # replaces the first. Both clients get a 200 and a change has vanished.
    #
    # THE BUG THIS REPLACES: read the task -> add 1 to the revision in Python -> write it.
    # Two requests can both read revision 4 and both write revision 5.
    #
    # THE FIX, in six steps (marked below):
    #   1. LOCK the task's row (SELECT ... FOR UPDATE). Anyone else updating it now waits.
    #   2. CHECK the rules against the task as it is right now (the `check` function).
    #   3. WRITE only the fields that were sent.
    #   4. ADD 1 to the revision.
    #   5. READ the result back while still holding the lock.
    #   6. COMMIT, which releases the lock and lets the next request in.
    #
    # WHY IT IS SAFE: the requests form a queue. The second one waits for the lock, and when it
    # gets in it reads the first one's committed result, so it sees revision 5 and writes 6.
    # The revision numbers come out 2, 3, 4, 5 with no gaps and no repeats. The request that
    # is last in the queue has the highest revision, so its values are the final ones ("winning").
    # ======================================================================================
    def update(
        self, user_id: int, task_id: int, changes: dict[str, Any], check: Callable[[Task], None]
    ) -> Task | None:
        session = self._session
        try:
            # (1) LOCK THE ROW. FOR UPDATE makes any other update to this task wait here until we commit,
            # and it returns the newest committed version once we get our turn (populate_existing makes
            # sure we do not reuse an older copy this session might hold). So the checks below, the
            # new values and the new revision are all worked out from the real current state.
            # The where() has user_id too, so another user's task is "not found", the same as a missing one.
            row = session.scalars(
                select(TaskRow)
                .where(TaskRow.id == task_id, TaskRow.user_id == user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if row is None:
                session.rollback()  # nothing to change; ends the transaction (the service turns None into a 404)
                return None
            # (2) CHECK THE RULES, INSIDE THE LOCK. `check` is handed in by the service. It holds the
            # expected_revision test (UP-4, a 409), the "done cannot go back to todo" rule (FR-8) and the
            # due date rule. Because it runs while we hold the lock, it looks at the task as it is NOW. If
            # the rules were checked before the lock, another request could change the task in between
            # and the rule would be checked against an old version.
            check(_to_task(row))  # raises to refuse: rules, or an expected revision that is stale
            # (3) WRITE ONLY WHAT WAS SENT. Only the fields in "changes" are set, which is what makes it partial.
            # A field that is not sent is not written, so another request's change to it is not undone
            # (test U-6: a title change and a status change at the same moment both stay).
            for field, value in changes.items():
                setattr(row, field, value.value if isinstance(value, TaskStatus) else value)
            # (4) ADD 1 TO THE REVISION. Safe in Python here, and only here, because we hold the lock: nobody
            # else can change the row between our read and our write. Without the lock this exact line is
            # the bug. Exactly 1, however many fields changed (UP-2).
            row.revision = row.revision + 1
            session.flush()  # send the UPDATE to the database now (still inside the transaction, lock still held)
            # Read the result back BEFORE committing. Afterwards another update could slip in, and
            # this response would show its revision instead of ours (UP-3, last bullet).
            # (5) READ THE RESULT BACK, STILL INSIDE THE LOCK.
            session.refresh(row)
            task = _to_task(row)
            # (6) COMMIT. This writes our changes and releases the lock, so the next waiting request can go.
            session.commit()
            return task
        except BaseException:
            # A refused update (a 409 or a 400 from check) or any error ends up here: undo everything and
            # release the lock. The task and its revision are exactly as they were (test U-3).
            session.rollback()
            raise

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
