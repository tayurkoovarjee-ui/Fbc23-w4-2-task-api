"""Cursor paging on the service layer: the cursor text, and walking a list page by page.

Fake repository and fake clock, no database. The real SQL is tested in
tests/api/test_cursor_paging.py.
"""

import base64
import json
from datetime import UTC, date, datetime

import pytest

from app import cursor
from app.domain import Cursor, NewTask, Task, TaskStatus
from app.errors import InvalidCursor
from app.services.task_service import TaskService
from tests.fakes import FakeClock, FakeTaskRepository

ALICE, BOB = 1, 2
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


def make_task(task_id, due=None):
    return Task(task_id, ALICE, f"t{task_id}", None, due, TaskStatus.todo, NOW, NOW)


def raw(text: str) -> str:
    """Cursor text built by hand, to make cursors that encode() would never produce."""
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.fixture
def service():
    return TaskService(FakeTaskRepository(), FakeClock())


def walk(service, user=ALICE, status=None, limit=3):
    """Follow next_cursor until it runs out. Returns every page's titles, in order."""
    pages, text = [], None
    while True:
        page = service.cursor_page(user, status, limit, text)
        pages.append([t.title for t in page.items])
        if page.next_cursor is None:
            return pages
        text = page.next_cursor


# ---- the cursor text


def test_a_cursor_round_trips_with_and_without_a_due_date():
    assert cursor.decode(cursor.encode(make_task(7, date(2026, 12, 9)))) == Cursor(date(2026, 12, 9), 7)
    assert cursor.decode(cursor.encode(make_task(8))) == Cursor(None, 8)


def test_a_cursor_is_safe_to_put_in_a_url():
    text = cursor.encode(make_task(123456, date(2026, 12, 9)))
    assert "=" not in text and "+" not in text and "/" not in text


@pytest.mark.parametrize(
    "text",
    [
        "not-a-cursor",
        "",
        "%%%",
        raw("not json"),
        raw("[1, 2]"),
        raw('{"d": null}'),  # no id
        raw('{"i": 5}'),  # no date field
        raw('{"d": null, "i": "5"}'),  # id as text
        raw('{"d": null, "i": 0}'),  # ids start at 1
        raw('{"d": null, "i": true}'),  # true is not an id
        raw('{"d": 20261209, "i": 5}'),  # date as a number
        raw('{"d": "next tuesday", "i": 5}'),  # date that is not a date
    ],
)
def test_a_cursor_this_api_did_not_make_is_refused(text):
    with pytest.raises(InvalidCursor):
        cursor.decode(text)


def test_the_error_is_a_400_named_invalid_cursor():
    assert InvalidCursor.status_code == 400 and InvalidCursor.message == "Invalid cursor"


# ---- walking the list


def test_every_task_comes_exactly_once_in_the_same_order_as_the_full_list(service):
    for n in range(1, 11):
        service.create(ALICE, NewTask(title=f"t{n:02d}", due_date=date(2026, 12, 2 + n % 4)))
    expected = [t.title for t in service.list(ALICE)]

    pages = walk(service, limit=3)

    assert [title for page in pages for title in page] == expected
    assert [len(p) for p in pages] == [3, 3, 3, 1]


def test_tasks_sharing_a_due_date_are_split_across_pages_without_repeats(service):
    for n in range(1, 8):
        service.create(ALICE, NewTask(title=f"t{n}", due_date=date(2026, 12, 5)))

    assert walk(service, limit=2) == [["t1", "t2"], ["t3", "t4"], ["t5", "t6"], ["t7"]]


def test_tasks_without_a_due_date_come_last_and_are_still_paged(service):
    service.create(ALICE, NewTask(title="undated 1"))
    service.create(ALICE, NewTask(title="dated", due_date=date(2026, 12, 9)))
    service.create(ALICE, NewTask(title="undated 2"))

    assert walk(service, limit=1) == [["dated"], ["undated 1"], ["undated 2"]]


def test_a_full_last_page_has_no_next_cursor(service):
    for n in range(1, 7):
        service.create(ALICE, NewTask(title=f"t{n}"))

    first = service.cursor_page(ALICE, None, 3, None)
    second = service.cursor_page(ALICE, None, 3, first.next_cursor)

    assert len(second.items) == 3 and second.next_cursor is None


def test_an_empty_list_is_one_empty_page_with_no_cursor(service):
    page = service.cursor_page(ALICE, None, 5, None)
    assert page.items == [] and page.next_cursor is None


def test_the_status_filter_applies_on_every_page(service):
    for n in range(1, 7):
        service.create(ALICE, NewTask(title=f"t{n}", status=TaskStatus.done if n % 2 == 0 else TaskStatus.todo))

    assert walk(service, status=TaskStatus.done, limit=2) == [["t2", "t4"], ["t6"]]


def test_one_users_tasks_never_appear_in_anothers_pages(service):
    service.create(ALICE, NewTask(title="alice"))
    service.create(BOB, NewTask(title="bob"))

    assert walk(service, user=ALICE) == [["alice"]]
    assert walk(service, user=BOB) == [["bob"]]


def test_a_bad_cursor_is_refused_before_anything_is_read(service):
    with pytest.raises(InvalidCursor):
        service.cursor_page(ALICE, None, 3, "garbage")
