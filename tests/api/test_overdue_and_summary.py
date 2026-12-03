"""NR-3 and NR-4 through the real API and a real database."""

import pytest

from tests.api.helpers import add_task, clock_at, day, long_ago, sign_in


def make_late(client, clock, headers, title, days_late, **fields):
    """Create a task that is overdue by now: made 30 days ago, due `days_late` days ago."""
    with clock_at(clock, long_ago(clock)):
        return add_task(client, headers, title, due_date=day(-days_late), **fields)


def test_s7_only_the_unfinished_task_due_yesterday_is_overdue(client, clock):
    h = sign_in(client)
    make_late(client, clock, h, "done yesterday", 1, status="done")
    make_late(client, clock, h, "todo yesterday", 1)
    add_task(client, h, "due tomorrow", due_date=day(1))
    add_task(client, h, "no due date")

    r = client.get("/tasks/overdue", headers=h)

    assert r.status_code == 200
    assert [t["title"] for t in r.json()] == ["todo yesterday"]


def test_s8_each_user_sees_only_their_own_overdue_tasks(client, clock):
    alice = sign_in(client, "alice@example.com")
    bob = sign_in(client, "bob@example.com")
    make_late(client, clock, alice, "alice late", 2)
    make_late(client, clock, bob, "bob late", 2)

    assert [t["title"] for t in client.get("/tasks/overdue", headers=alice).json()] == ["alice late"]
    assert [t["title"] for t in client.get("/tasks/overdue", headers=bob).json()] == ["bob late"]


def test_the_most_overdue_task_comes_first(client, clock):
    h = sign_in(client)
    make_late(client, clock, h, "1 day late", 1)
    make_late(client, clock, h, "10 days late", 10)
    make_late(client, clock, h, "3 days late", 3)

    r = client.get("/tasks/overdue", headers=h)

    assert [t["title"] for t in r.json()] == ["10 days late", "3 days late", "1 day late"]


def test_s9_a_user_with_no_tasks_gets_a_summary_of_zeros(client):
    h = sign_in(client)
    r = client.get("/tasks/summary", headers=h)
    assert r.status_code == 200
    assert r.json() == {"todo": 0, "in_progress": 0, "done": 0, "overdue": 0, "total": 0}


def test_s10_counts_are_right_and_the_statuses_add_up_to_the_total(client, clock):
    h = sign_in(client)
    make_late(client, clock, h, "todo, late", 2)
    add_task(client, h, "todo")
    add_task(client, h, "todo, later", due_date=day(4))
    make_late(client, clock, h, "doing, late", 1, status="in_progress")
    add_task(client, h, "doing", status="in_progress")
    make_late(client, clock, h, "done, was due", 3, status="done")  # done is never overdue

    body = client.get("/tasks/summary", headers=h).json()

    assert body == {"todo": 3, "in_progress": 2, "done": 1, "overdue": 2, "total": 6}
    assert body["todo"] + body["in_progress"] + body["done"] == body["total"]


def test_e7_overdue_and_summary_are_not_read_as_a_task_id(client):
    # If these routes were written below /tasks/{task_id}, "overdue" would be
    # parsed as a task id and the answer would be a 400, not a 200.
    h = sign_in(client)
    assert client.get("/tasks/overdue", headers=h).status_code == 200
    assert client.get("/tasks/summary", headers=h).status_code == 200


def test_e9_the_summarys_overdue_number_matches_the_overdue_list(client, clock):
    h = sign_in(client)
    make_late(client, clock, h, "late 1", 1)
    make_late(client, clock, h, "late 2", 4, status="in_progress")
    make_late(client, clock, h, "late but done", 2, status="done")
    add_task(client, h, "fine", due_date=day(2))

    overdue = client.get("/tasks/overdue", headers=h).json()
    summary = client.get("/tasks/summary", headers=h).json()

    assert summary["overdue"] == len(overdue) == 2


@pytest.mark.parametrize("path", ["/tasks/overdue", "/tasks/summary"])
def test_the_new_endpoints_need_a_token(client, path):
    assert client.get(path).status_code == 401
