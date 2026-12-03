"""Unit tests for the new requirements (NR-1 to NR-4), on the service layer only.

No database and no real clock: the service gets a fake repository and a fake clock.
The fake clock says it is 2026-12-02, 12:00 UTC, unless a test moves it.

Tasks with a due date in the past cannot be created through the service any more
(NR-2), so tests that need one put it straight into the fake repository, the way
an old task from before the rule would already be in the database.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain import NewTask, TaskStatus, TaskSummary
from app.errors import InvalidDueDate
from app.services.task_service import TaskService
from tests.fakes import FakeClock, FakeTaskRepository

ALICE, BOB = 1, 2
TODAY = date(2026, 12, 2)  # what FakeClock() says


def day(offset: int) -> date:
    """A date relative to the fake today: day(-1) is yesterday, day(1) is tomorrow."""
    return TODAY + timedelta(days=offset)


@pytest.fixture
def repo():
    return FakeTaskRepository()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def service(repo, clock):
    return TaskService(repo, clock)


# ---------------------------------------------------------------- NR-1 pagination


def test_s1_page_two_with_limit_three_of_seven_tasks(service):
    for n in range(1, 8):
        service.create(ALICE, NewTask(f"t{n}", due_date=day(n)))  # t1 is due first, t7 last

    page = service.page(ALICE, None, limit=3, offset=3)

    assert [t.title for t in page.items] == ["t4", "t5", "t6"]
    assert page.total == 7


def test_s2_an_offset_past_the_end_gives_an_empty_page_and_the_right_total(service):
    for n in range(1, 8):
        service.create(ALICE, NewTask(f"t{n}"))

    page = service.page(ALICE, None, limit=3, offset=100)

    assert page.items == []
    assert page.total == 7


def test_e2_the_total_follows_the_status_filter(service):
    # 3 done and 2 todo. Asking for done, two at a time, must report 3, not 5.
    for n in range(3):
        service.create(ALICE, NewTask(f"done {n}", status=TaskStatus.done))
    for n in range(2):
        service.create(ALICE, NewTask(f"todo {n}"))

    page = service.page(ALICE, TaskStatus.done, limit=2, offset=0)

    assert len(page.items) == 2
    assert page.total == 3
    assert all(t.status == TaskStatus.done for t in page.items)


# ---------------------------------------------------------------- NR-2 no past due dates


def test_s4_creating_a_task_due_yesterday_is_refused(service):
    with pytest.raises(InvalidDueDate):
        service.create(ALICE, NewTask("late", due_date=day(-1)))


def test_s5_creating_a_task_due_today_is_accepted(service):
    task = service.create(ALICE, NewTask("today", due_date=day(0)))
    assert task.due_date == TODAY


def test_a_refused_task_is_not_saved(service, repo):
    with pytest.raises(InvalidDueDate):
        service.create(ALICE, NewTask("late", due_date=day(-1)))
    assert repo.tasks == {}


def test_s6_the_title_of_a_task_with_a_passed_due_date_can_be_changed(service, repo):
    old = repo.add(ALICE, NewTask("Old title", due_date=day(-5)))

    updated = service.update(ALICE, old.id, {"title": "New title"})

    assert updated.title == "New title"
    assert updated.due_date == day(-5)  # untouched


def test_e5_sending_the_same_past_due_date_again_is_not_a_change(service, repo):
    # The web edit form sends every field back, including the old date.
    old = repo.add(ALICE, NewTask("Old", due_date=day(-5)))
    updated = service.update(ALICE, old.id, {"title": "Renamed", "due_date": day(-5)})
    assert updated.title == "Renamed"


def test_e5_moving_a_due_date_into_the_past_is_refused(service):
    task = service.create(ALICE, NewTask("Later", due_date=day(3)))
    with pytest.raises(InvalidDueDate):
        service.update(ALICE, task.id, {"due_date": day(-1)})


def test_e5_changing_a_past_due_date_to_a_different_past_date_is_refused(service, repo):
    old = repo.add(ALICE, NewTask("Old", due_date=day(-5)))
    with pytest.raises(InvalidDueDate):
        service.update(ALICE, old.id, {"due_date": day(-3)})


def test_e5_a_past_due_date_can_be_cleared(service, repo):
    old = repo.add(ALICE, NewTask("Old", due_date=day(-5)))
    assert service.update(ALICE, old.id, {"due_date": None}).due_date is None


def test_a_refused_update_leaves_the_task_as_it_was(service):
    task = service.create(ALICE, NewTask("Keep", due_date=day(3)))
    with pytest.raises(InvalidDueDate):
        service.update(ALICE, task.id, {"title": "Changed", "due_date": day(-1)})
    assert service.get(ALICE, task.id).title == "Keep"


# ---------------------------------------------------------------- NR-3 overdue


def test_s7_only_the_unfinished_task_due_yesterday_is_overdue(service, repo):
    repo.add(ALICE, NewTask("done yesterday", due_date=day(-1), status=TaskStatus.done))
    repo.add(ALICE, NewTask("todo yesterday", due_date=day(-1), status=TaskStatus.todo))
    repo.add(ALICE, NewTask("due tomorrow", due_date=day(1)))
    repo.add(ALICE, NewTask("no due date"))

    assert [t.title for t in service.overdue(ALICE)] == ["todo yesterday"]


def test_s8_each_user_sees_only_their_own_overdue_tasks(service, repo):
    repo.add(ALICE, NewTask("alice late", due_date=day(-2)))
    repo.add(BOB, NewTask("bob late", due_date=day(-2)))

    assert [t.title for t in service.overdue(ALICE)] == ["alice late"]
    assert [t.title for t in service.overdue(BOB)] == ["bob late"]


def test_e6_the_most_overdue_task_comes_first(service, repo):
    # Added in a mixed order, so the result cannot just be insertion order.
    repo.add(ALICE, NewTask("1 day late", due_date=day(-1)))
    repo.add(ALICE, NewTask("10 days late", due_date=day(-10)))
    repo.add(ALICE, NewTask("3 days late", due_date=day(-3)))

    assert [t.title for t in service.overdue(ALICE)] == ["10 days late", "3 days late", "1 day late"]


def test_e4_a_task_becomes_overdue_exactly_at_midnight(service, repo, clock):
    repo.add(ALICE, NewTask("due 1 Dec", due_date=date(2026, 12, 1)))

    clock.set(datetime(2026, 12, 1, 23, 59, 59, tzinfo=UTC))  # still its due date
    assert service.overdue(ALICE) == []

    clock.advance(seconds=1)  # 00:00:00 on 2 Dec
    assert [t.title for t in service.overdue(ALICE)] == ["due 1 Dec"]


# ---------------------------------------------------------------- NR-4 summary


def test_s9_a_user_with_no_tasks_gets_zeros(service):
    assert service.summary(ALICE) == TaskSummary(todo=0, in_progress=0, done=0, overdue=0, total=0)


def test_s10_counts_are_right_and_the_statuses_add_up_to_the_total(service, repo):
    repo.add(ALICE, NewTask("todo, late", due_date=day(-2), status=TaskStatus.todo))
    repo.add(ALICE, NewTask("todo", status=TaskStatus.todo))
    repo.add(ALICE, NewTask("todo, later", due_date=day(4), status=TaskStatus.todo))
    repo.add(ALICE, NewTask("doing, late", due_date=day(-1), status=TaskStatus.in_progress))
    repo.add(ALICE, NewTask("doing", status=TaskStatus.in_progress))
    repo.add(ALICE, NewTask("done, was due", due_date=day(-3), status=TaskStatus.done))  # done is never overdue

    summary = service.summary(ALICE)

    assert (summary.todo, summary.in_progress, summary.done) == (3, 2, 1)
    assert summary.overdue == 2
    assert summary.total == 6
    assert summary.todo + summary.in_progress + summary.done == summary.total


def test_e12_the_summary_ignores_another_users_tasks(service, repo):
    repo.add(ALICE, NewTask("mine", due_date=day(-1)))
    repo.add(BOB, NewTask("his 1", due_date=day(-1)))
    repo.add(BOB, NewTask("his 2", status=TaskStatus.done))

    assert service.summary(ALICE) == TaskSummary(todo=1, in_progress=0, done=0, overdue=1, total=1)
