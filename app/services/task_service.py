# Annotations are read lazily here because this class has a method called "list",
# which would otherwise hide the built-in list in "-> list[Task]" below it.
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any
from uuid import UUID

from app.clock import Clock
from app import cursor
from app.domain import CreateOutcome, CursorPage, NewTask, Ordering, Task, TaskPage, TaskStatus, TaskSummary, Window
from app.errors import (
    IdempotencyKeyReused,
    InvalidCursor,
    InvalidDueDate,
    InvalidStatusTransition,
    RevisionConflict,
    TaskNotFound,
)
from app.repositories.interfaces import TaskRepository


class TaskService:
    """The business rules for tasks. No HTTP and no SQL in here."""

    def __init__(self, tasks: TaskRepository, clock: Clock) -> None:
        self._tasks = tasks
        # The service never reads the system clock. It asks this object, so a test
        # can hand it a fake clock with whatever date it needs.
        self._clock = clock

    def today(self) -> date:
        return self._clock.today()

    def create(self, user_id: int, new: NewTask) -> Task:
        # NR-2: a new task cannot start out already late.
        self._reject_past(new.due_date)
        return self._tasks.add(user_id, new)

    def create_once(self, user_id: int, key: UUID, new: NewTask) -> CreateOutcome:
        """Create a task for a request that carries an Idempotency-Key (Week 5, IK-2 to IK-5).

        Sending the same request again with the same key does not make a second task: it
        gets back what the first one got. The same key with different content is refused (IK-3)."""
        # The due date rule only runs when a task is really being made. A repeat of a request that
        # worked yesterday must still get its old answer, even though its due date is now in the past.
        outcome = self._tasks.add_once(user_id, key, _fingerprint(new), new, lambda: self._reject_past(new.due_date))
        if outcome.mismatch:
            raise IdempotencyKeyReused()
        return outcome

    def list(self, user_id: int, status: TaskStatus | None = None) -> list[Task]:
        # Every task, no paging. The web pages use this; the API uses page().
        return self._tasks.list_for_user(user_id, status)

    def page(self, user_id: int, status: TaskStatus | None, limit: int, offset: int) -> TaskPage:
        # NR-1. limit and offset were already range-checked at the edge (the route).
        items, total = self._tasks.page_for_user(user_id, status, limit, offset)
        return TaskPage(items=items, total=total, limit=limit, offset=offset)

    def cursor_page(
        self, user_id: int, status: TaskStatus | None, limit: int, cursor_text: str | None
    ) -> CursorPage:
        # Paging by cursor: "the tasks after the last one you saw". decode() raises
        # InvalidCursor (a 400) for text that is not a cursor this API made.
        after = cursor.decode(cursor_text) if cursor_text else None
        items, more = self._tasks.page_after(user_id, status, limit, after)
        # Only a full page with more behind it has a next cursor: the last task it shows.
        return CursorPage(items=items, limit=limit, next_cursor=cursor.encode(items[-1]) if more else None)

    def window(
        self,
        user_id: int,
        status: TaskStatus | None,
        search: str,
        ordering: Ordering,
        limit: int,
        after_text: str | None = None,
        before_text: str | None = None,
    ) -> Window:
        """One screenful of tasks that can be walked forward and back (the web page).

        With no cursor it is the first page. `after_text` is a next_cursor from an earlier
        window, `before_text` is a prev_cursor. A cursor that is not valid for this ordering, or
        that no longer finds anything (its task was deleted, say), falls back to the first page
        instead of an error, because a person following an old link wants a page, not a 400."""
        after = before = None
        try:
            if after_text:
                after = cursor.decode_position(after_text, ordering)
            elif before_text:
                before = cursor.decode_position(before_text, ordering)
        except InvalidCursor:
            pass  # start again from the first page

        tasks, more = self._tasks.page_window(user_id, status, search, ordering, limit, after, before)
        # Nothing found past the cursor, or walking back hit the start with room to spare:
        # show the first page instead, so a page is never empty or short for no reason.
        if (after or before) and (not tasks or (before and not more and len(tasks) < limit)):
            after = before = None
            tasks, more = self._tasks.page_window(user_id, status, search, ordering, limit, None, None)

        has_prev = bool(after) or bool(before and more)
        has_next = bool(before) or more
        return Window(
            items=tasks,
            prev_cursor=cursor.encode_position(ordering, tasks[0]) if tasks and has_prev else None,
            next_cursor=cursor.encode_position(ordering, tasks[-1]) if tasks and has_next else None,
        )

    def overdue(self, user_id: int) -> list[Task]:
        # NR-3
        return self._tasks.list_overdue(user_id, self._clock.today())

    def summary(self, user_id: int) -> TaskSummary:
        # NR-4
        by_status = self._tasks.count_by_status(user_id)
        return TaskSummary(
            todo=by_status[TaskStatus.todo],
            in_progress=by_status[TaskStatus.in_progress],
            done=by_status[TaskStatus.done],
            overdue=self._tasks.count_overdue(user_id, self._clock.today()),
            # The three statuses are every status a task can have, so they add up to the total.
            total=sum(by_status.values()),
        )

    def get(self, user_id: int, task_id: int) -> Task:
        task = self._tasks.get(user_id, task_id)
        if task is None:
            # Same answer whether it does not exist or belongs to someone else.
            raise TaskNotFound()
        return task

    def update(
        self, user_id: int, task_id: int, changes: dict[str, Any], expected_revision: int | None = None
    ) -> Task:
        # The rules run inside the repository, while it holds the task's lock, so they are checked
        # against the task as it is at that moment and not as it was a moment ago (Week 5). Reading
        # the task first and updating after would let another request change it in between.
        def check(current: Task) -> None:
            # UP-4: the client says which revision it meant to change. If the task has moved on,
            # change nothing. Without expected_revision the update just goes on top of the latest one.
            if expected_revision is not None and current.revision != expected_revision:
                raise RevisionConflict()
            # FR-8: a finished task cannot be reopened as todo. The rule is here
            # because it is a business rule, so it is the same whichever route or
            # database is used. (done -> in_progress is allowed.)
            if current.status == TaskStatus.done and changes.get("status") == TaskStatus.todo:
                raise InvalidStatusTransition()
            # NR-2: only a due date that is being CHANGED has to be today or later. Sending
            # back the date the task already has (the web edit form does) is not a change,
            # and neither is clearing it. So a late task can still be renamed or finished.
            if "due_date" in changes and changes["due_date"] != current.due_date:
                self._reject_past(changes["due_date"])

        updated = self._tasks.update(user_id, task_id, changes, check)
        if updated is None:
            # Same answer whether it does not exist or belongs to someone else.
            raise TaskNotFound()
        return updated

    def delete(self, user_id: int, task_id: int) -> None:
        if not self._tasks.delete(user_id, task_id):
            raise TaskNotFound()

    def _reject_past(self, due_date: date | None) -> None:
        today = self._clock.today()
        # "<" and not "<=": a task due today is fine (S-5).
        if due_date is not None and due_date < today:
            raise InvalidDueDate(f"Due date cannot be earlier than today ({today.isoformat()}, UTC)")


def _fingerprint(new: NewTask) -> str:
    """What counts as "the same content" for an Idempotency-Key (decision record 0007):
    the four things a create request can set, after validation has trimmed the title.
    Written in a fixed order and format, so the same request always gives the same hash."""
    content = {
        "title": new.title,
        "description": new.description,
        "due_date": new.due_date.isoformat() if new.due_date else None,
        "status": new.status.value,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
