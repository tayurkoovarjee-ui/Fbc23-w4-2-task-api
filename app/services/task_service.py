# Annotations are read lazily here because this class has a method called "list",
# which would otherwise hide the built-in list in "-> list[Task]" below it.
from __future__ import annotations

from datetime import date
from typing import Any

from app.clock import Clock
from app import cursor
from app.domain import CursorPage, NewTask, Ordering, Task, TaskPage, TaskStatus, TaskSummary, Window
from app.errors import InvalidCursor, InvalidDueDate, InvalidStatusTransition, TaskNotFound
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

    def update(self, user_id: int, task_id: int, changes: dict[str, Any]) -> Task:
        # Fetching first also does the ownership check and gives us the current status.
        current = self.get(user_id, task_id)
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
        updated = self._tasks.update(user_id, task_id, changes)
        if updated is None:
            raise TaskNotFound()  # deleted between the two calls
        return updated

    def delete(self, user_id: int, task_id: int) -> None:
        if not self._tasks.delete(user_id, task_id):
            raise TaskNotFound()

    def _reject_past(self, due_date: date | None) -> None:
        today = self._clock.today()
        # "<" and not "<=": a task due today is fine (S-5).
        if due_date is not None and due_date < today:
            raise InvalidDueDate(f"Due date cannot be earlier than today ({today.isoformat()}, UTC)")
