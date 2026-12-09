"""Week 5 rules on the service layer, with the fake repository (no database).

These check the rules. They cannot show that the code is safe when requests arrive together, because
the fake runs one thing at a time: tests/api/test_idempotent_create.py and test_safe_update.py do that."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain import NewTask, TaskStatus
from app.errors import IdempotencyKeyReused, InvalidDueDate, InvalidStatusTransition, RevisionConflict, TaskNotFound
from app.schemas import TaskUpdate
from app.services.task_service import TaskService, _fingerprint
from tests.fakes import FakeClock, FakeTaskRepository

ALICE, BOB = 1, 2


@pytest.fixture
def repo():
    return FakeTaskRepository()


@pytest.fixture
def service(repo):
    return TaskService(repo, FakeClock())


def key() -> uuid.UUID:
    return uuid.uuid4()


# ---- create_once


def test_the_first_create_makes_a_task_with_revision_1(service):
    outcome = service.create_once(ALICE, key(), NewTask(title="a"))
    assert outcome.task.revision == 1 and not outcome.replayed


def test_a_repeat_returns_the_first_task_and_makes_no_new_one(service, repo):
    k = key()
    first = service.create_once(ALICE, k, NewTask(title="a"))
    again = service.create_once(ALICE, k, NewTask(title="a"))
    assert again.replayed and again.task == first.task
    assert len(repo.tasks) == 1


def test_a_repeat_after_the_task_changed_still_gets_the_first_answer(service):
    k = key()
    first = service.create_once(ALICE, k, NewTask(title="a")).task
    service.update(ALICE, first.id, {"title": "changed"})
    assert service.create_once(ALICE, k, NewTask(title="a")).task == first


def test_the_same_key_with_other_content_is_refused_and_nothing_changes(service, repo):
    k = key()
    service.create_once(ALICE, k, NewTask(title="a"))
    with pytest.raises(IdempotencyKeyReused):
        service.create_once(ALICE, k, NewTask(title="b"))
    assert [t.title for t in repo.tasks.values()] == ["a"]


def test_a_key_belongs_to_its_user(service, repo):
    k = key()
    a = service.create_once(ALICE, k, NewTask(title="a")).task
    b = service.create_once(BOB, k, NewTask(title="b")).task
    assert a.id != b.id and (a.user_id, b.user_id) == (ALICE, BOB)


def test_a_refused_create_leaves_no_key_behind(service, repo):
    k, yesterday = key(), FakeClock().today() - timedelta(days=1)
    with pytest.raises(InvalidDueDate):
        service.create_once(ALICE, k, NewTask(title="a", due_date=yesterday))
    assert repo.keys == {} and repo.tasks == {}
    assert service.create_once(ALICE, k, NewTask(title="other content")).task.title == "other content"


def test_a_repeat_is_not_checked_against_the_due_date_again(service):
    k, clock = key(), FakeClock()
    soon = clock.today() + timedelta(days=1)
    first = service.create_once(ALICE, k, NewTask(title="a", due_date=soon)).task
    later = TaskService(service._tasks, _Later(clock, days=5))  # the same repository, five days on
    assert later.create_once(ALICE, k, NewTask(title="a", due_date=soon)).task == first


class _Later:
    def __init__(self, clock, days):
        self._clock, self._days = clock, days

    def today(self):
        return self._clock.today() + timedelta(days=self._days)

    def now(self):
        return self._clock.now() + timedelta(days=self._days)


@pytest.mark.parametrize("field, value", [("title", "b"), ("description", "d"), ("due_date", "x"), ("status", TaskStatus.done)])
def test_the_fingerprint_changes_with_every_field(field, value):
    from datetime import date

    base = NewTask(title="a")
    other = NewTask(**{"title": "a", field: date(2030, 1, 1) if field == "due_date" else value})
    assert _fingerprint(base) != _fingerprint(other)


def test_the_fingerprint_is_the_same_for_the_same_content():
    assert _fingerprint(NewTask(title="a")) == _fingerprint(NewTask(title="a", description=None, status=TaskStatus.todo))
    assert len(_fingerprint(NewTask(title="a"))) == 64


# ---- update and revision


def make(service, **fields):
    return service.create(ALICE, NewTask(title="t", **fields))


def test_every_update_adds_exactly_1(service):
    task = make(service)
    assert service.update(ALICE, task.id, {"title": "a"}).revision == 2
    assert service.update(ALICE, task.id, {"title": "b", "description": "d", "status": TaskStatus.done}).revision == 3


def test_a_refused_update_leaves_the_task_and_revision_alone(service, repo):
    task = make(service, status=TaskStatus.done)
    with pytest.raises(InvalidStatusTransition):
        service.update(ALICE, task.id, {"title": "x", "status": TaskStatus.todo})
    assert repo.tasks[task.id] == task


def test_an_update_to_a_missing_or_someone_elses_task_is_a_not_found(service):
    task = make(service)
    with pytest.raises(TaskNotFound):
        service.update(BOB, task.id, {"title": "x"})
    with pytest.raises(TaskNotFound):
        service.update(ALICE, 999, {"title": "x"})


def test_the_expected_revision_must_match(service, repo):
    task = make(service)
    assert service.update(ALICE, task.id, {"title": "ok"}, expected_revision=1).revision == 2
    with pytest.raises(RevisionConflict):
        service.update(ALICE, task.id, {"title": "stale"}, expected_revision=1)
    assert repo.tasks[task.id].title == "ok" and repo.tasks[task.id].revision == 2


def test_the_revision_check_comes_before_the_status_rule(service):
    task = make(service, status=TaskStatus.done)
    with pytest.raises(RevisionConflict):
        service.update(ALICE, task.id, {"status": TaskStatus.todo}, expected_revision=7)


# ---- the request shape


@pytest.mark.parametrize("body", [{}, {"expected_revision": 1}, {"nothing": 1}])
def test_an_update_with_nothing_to_change_is_invalid(body):
    with pytest.raises(ValidationError, match="at least one"):
        TaskUpdate(**body)


@pytest.mark.parametrize("body", [{"title": "t"}, {"description": None}, {"due_date": None}, {"status": "done"}, {"description": ""}])
def test_each_field_on_its_own_is_enough(body):
    assert TaskUpdate(**body).model_fields_set == set(body)


@pytest.mark.parametrize("bad", [0, -3])
def test_expected_revision_must_be_1_or_more(bad):
    with pytest.raises(ValidationError):
        TaskUpdate(title="t", expected_revision=bad)


def test_the_snapshot_round_trips_exactly():
    from datetime import date

    from app.domain import Task
    from app.repositories.tasks import _from_snapshot, _snapshot

    now = datetime(2026, 12, 2, 12, 0, 0, 123456, tzinfo=UTC)
    for due in (None, date(2027, 1, 2)):
        task = Task(7, 1, "ü title", None, due, TaskStatus.in_progress, now, now, 4)
        assert _from_snapshot(_snapshot(task)) == task
