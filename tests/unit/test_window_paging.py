"""Paging by cursor with a sort menu, forward and back, on the service layer.

Fake repository, no database. tests/api/test_window_paging.py runs the same checks on real SQL."""

import base64
import json
from datetime import UTC, date, datetime

import pytest

from app import cursor
from app.domain import NewTask, Ordering, Task, TaskStatus
from app.errors import InvalidCursor
from app.services.task_service import TaskService
from tests.fakes import FakeClock, FakeTaskRepository
from tests.window_data import D1, ORDERINGS, ROWS, expected_ids

ALICE, BOB = 1, 2
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


@pytest.fixture
def service():
    repo = FakeTaskRepository()
    for row in ROWS:
        repo.add(ALICE, NewTask(title=row.title, due_date=row.due, status=row.status, description=f"about {row.title}"))
    return TaskService(repo, FakeClock())


def ids(window):
    return [t.id for t in window.items]


def forward(service, ordering, limit, **filters):
    """Every window from the start to the end, following next_cursor."""
    windows, after = [], None
    while True:
        w = service.window(ALICE, filters.get("status"), filters.get("search", ""), ordering, limit, after_text=after)
        windows.append(w)
        if w.next_cursor is None:
            return windows
        after = w.next_cursor


def backward(service, ordering, limit, last):
    """From the last window back to the first, following prev_cursor."""
    windows, w = [last], last
    while w.prev_cursor is not None:
        w = service.window(ALICE, None, "", ordering, limit, before_text=w.prev_cursor)
        windows.append(w)
    return windows


# ---- every sort order, both ways


@pytest.mark.parametrize("ordering", ORDERINGS, ids=lambda o: o.name)
@pytest.mark.parametrize("limit", [1, 3, 5, 20])
def test_walking_forward_gives_every_task_once_in_the_right_order(service, ordering, limit):
    windows = forward(service, ordering, limit)
    assert [i for w in windows for i in ids(w)] == expected_ids(ordering)
    assert all(len(w.items) == limit for w in windows[:-1])


@pytest.mark.parametrize("ordering", ORDERINGS, ids=lambda o: o.name)
def test_walking_back_gives_the_same_pages_in_reverse(service, ordering):
    windows = forward(service, ordering, 4)
    back = backward(service, ordering, 4, windows[-1])
    assert [ids(w) for w in back] == [ids(w) for w in reversed(windows)]


def test_the_first_window_has_no_previous_and_the_last_has_no_next(service):
    windows = forward(service, Ordering("due_date"), 4)
    assert windows[0].prev_cursor is None and windows[0].next_cursor
    assert windows[-1].prev_cursor and windows[-1].next_cursor is None
    assert all(w.prev_cursor and w.next_cursor for w in windows[1:-1])


def test_everything_in_one_window_has_neither_cursor(service):
    w = service.window(ALICE, None, "", Ordering("title"), 50)
    assert len(w.items) == len(ROWS) and w.prev_cursor is None and w.next_cursor is None


def test_a_page_that_fills_the_list_exactly_has_no_next(service):
    w = service.window(ALICE, None, "", Ordering("title"), len(ROWS))
    assert w.next_cursor is None


# ---- the due date's special cases


def test_the_cursor_can_sit_inside_the_tasks_without_a_due_date(service):
    ordering = Ordering("due_date")
    first = service.window(ALICE, None, "", ordering, 8)  # the 8 dated tasks fill it exactly
    second = service.window(ALICE, None, "", ordering, 2, after_text=first.next_cursor)  # undated, 2 of 3
    third = service.window(ALICE, None, "", ordering, 2, after_text=second.next_cursor)
    assert ids(second) == [2, 6] and ids(third) == [9] and third.next_cursor is None
    # and back out of the undated ones into the dated ones
    back = service.window(ALICE, None, "", ordering, 2, before_text=second.prev_cursor)
    assert ids(back) == ids(first)[-2:]


# ---- filters


def test_the_status_filter_and_the_search_apply_on_every_window(service):
    windows = forward(service, Ordering("title"), 2, status=TaskStatus.todo)
    todo = [r.id for r in ROWS if r.status == TaskStatus.todo]
    assert sorted(i for w in windows for i in ids(w)) == sorted(todo)

    windows = forward(service, Ordering("created_at"), 2, search="APPLE")  # not case sensitive
    assert [i for w in windows for i in ids(w)] == [1 + n for n, r in enumerate(ROWS) if "apple" in r.title.lower()]


def test_a_percent_sign_in_the_search_is_just_a_character(service):
    service._tasks.add(ALICE, NewTask(title="100% done"))
    service._tasks.add(ALICE, NewTask(title="100 percent"))
    found = service.window(ALICE, None, "100%", Ordering("created_at"), 10)
    assert [t.title for t in found.items] == ["100% done"]


def test_one_users_tasks_never_appear_in_anothers_windows(service):
    service._tasks.add(BOB, NewTask(title="bob"))
    mine = service.window(ALICE, None, "", Ordering("created_at"), 50)
    assert "bob" not in [t.title for t in mine.items]
    bobs = service.window(BOB, None, "", Ordering("created_at"), 50)
    assert [t.title for t in bobs.items] == ["bob"]


# ---- cursors that do not fit


def test_a_cursor_made_for_another_ordering_starts_again_at_the_first_page(service):
    by_title = service.window(ALICE, None, "", Ordering("title"), 3)
    stale = service.window(ALICE, None, "", Ordering("due_date"), 3, after_text=by_title.next_cursor)
    assert ids(stale) == ids(service.window(ALICE, None, "", Ordering("due_date"), 3))


def test_a_cursor_whose_task_was_deleted_still_continues_from_its_place(service):
    ordering = Ordering("created_at")
    first = service.window(ALICE, None, "", ordering, 3)
    service._tasks.delete(ALICE, first.items[-1].id)
    second = service.window(ALICE, None, "", ordering, 3, after_text=first.next_cursor)
    assert ids(second) == [4, 5, 6]


def test_a_cursor_past_the_end_falls_back_to_the_first_page(service):
    ordering = Ordering("created_at")
    last_id = ROWS[-1].id
    end = cursor.encode_position(ordering, Task(last_id, ALICE, "x", None, None, TaskStatus.todo, NOW, NOW))
    assert ids(service.window(ALICE, None, "", ordering, 3, after_text=end)) == [1, 2, 3]


def test_going_back_to_a_short_first_page_shows_a_full_first_page_instead(service):
    ordering = Ordering("created_at")
    second = service.window(ALICE, None, "", ordering, 3, after_text=service.window(ALICE, None, "", ordering, 3).next_cursor)
    # a cursor in the 2nd place of the list, with only 1 task before it
    near_start = cursor.encode_position(ordering, second.items[0].__class__(2, ALICE, "x", None, None, TaskStatus.todo, NOW, NOW))
    assert ids(service.window(ALICE, None, "", ordering, 3, before_text=near_start)) == [1, 2, 3]


@pytest.mark.parametrize("text", ["junk", "", "%%%"])
def test_junk_cursor_text_falls_back_to_the_first_page(service, text):
    assert ids(service.window(ALICE, None, "", Ordering("title"), 3, after_text=text or "!")) == expected_ids(Ordering("title"))[:3]


# ---- the cursor text itself


def raw(payload) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def task(due=None, title="T", status=TaskStatus.todo, task_id=7):
    return Task(task_id, ALICE, title, None, due, status, NOW, NOW)


@pytest.mark.parametrize(
    "ordering, made_from",
    [
        (Ordering("created_at"), task()),
        (Ordering("due_date", True), task(due=date(2027, 1, 12))),
        (Ordering("due_date"), task(due=None)),
        (Ordering("title"), task(title="Éclair & Co")),
        (Ordering("status", True), task(status=TaskStatus.in_progress)),
    ],
)
def test_a_position_cursor_round_trips(ordering, made_from):
    position = cursor.decode_position(cursor.encode_position(ordering, made_from), ordering)
    assert position.id == 7
    assert position.value == {
        "created_at": NOW, "due_date": made_from.due_date, "title": made_from.title, "status": made_from.status.value,
    }[ordering.field]


@pytest.mark.parametrize(
    "payload",
    [
        {"o": "title:asc", "v": "x", "i": 0},  # ids start at 1
        {"o": "title:asc", "v": "x", "i": True},
        {"o": "title:asc", "v": 5, "i": 1},  # a title is text
        {"o": "title:asc", "i": 1},  # no value
        {"o": "title:desc", "v": "x", "i": 1},  # another ordering
        {"o": "due_date:asc", "v": "next week", "i": 1},
        {"o": "created_at:asc", "v": "2026-12-02T12:00:00", "i": 1},  # no time zone
        {"o": "status:asc", "v": "waiting", "i": 1},
        [1, 2],
    ],
)
def test_a_position_cursor_that_does_not_fit_is_refused(payload):
    ordering = Ordering("title")
    if isinstance(payload, dict) and payload.get("o", "").startswith(("due_date", "created_at", "status")):
        ordering = Ordering(payload["o"].split(":")[0])
    with pytest.raises(InvalidCursor):
        cursor.decode_position(raw(payload), ordering)
