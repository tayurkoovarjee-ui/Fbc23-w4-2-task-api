"""Week 5, part 2: updating a task safely (UP-1 to UP-4), on the real API and a real PostgreSQL.

U-1 to U-8 are the specified scenarios. U-5, U-6 and U-8 send their requests at the same moment
and are the ones that fail on code without the protection."""

import pytest

from tests.api.concurrency import fire_together
from tests.api.helpers import add_task, day, sign_in

N = 25  # requests sent at the same moment


def patch(client, h, task_id, **body):
    return client.patch(f"/tasks/{task_id}", json=body, headers=h)


def get(client, h, task_id) -> dict:
    return client.get(f"/tasks/{task_id}", headers=h).json()


@pytest.fixture
def setup(client):
    h = sign_in(client)
    return client, h, add_task(client, h, "original", description="original description", status="in_progress")


# ---- UP-1 and UP-2: what can be updated, and the revision


def test_every_task_response_carries_a_revision(setup):
    client, h, task = setup
    assert task["revision"] == 1
    assert get(client, h, task["id"])["revision"] == 1
    assert client.get("/tasks", headers=h).json()["items"][0]["revision"] == 1
    assert client.get("/tasks/cursor", headers=h).json()["items"][0]["revision"] == 1
    assert client.get("/tasks/overdue", headers=h).json() == []


def test_u1_updating_only_the_title_leaves_the_rest_and_adds_1_to_the_revision(setup):
    client, h, task = setup
    r = patch(client, h, task["id"], title="renamed")
    assert r.status_code == 200
    now = r.json()
    assert (now["title"], now["description"], now["status"]) == ("renamed", "original description", "in_progress")
    assert now["revision"] == 2


def test_u2_updating_three_fields_in_one_request_adds_1_not_3(setup):
    client, h, task = setup
    now = patch(client, h, task["id"], title="t", description="d", status="done").json()
    assert (now["title"], now["description"], now["status"]) == ("t", "d", "done")
    assert now["revision"] == 2


def test_the_due_date_still_works_and_counts_as_an_update(setup):
    client, h, task = setup
    now = patch(client, h, task["id"], due_date=day(3)).json()
    assert now["due_date"] == day(3) and now["revision"] == 2


def test_an_update_that_changes_nothing_still_adds_1(setup):
    # "Every successful update increases it by exactly 1". Sending the values the task already has
    # is a successful update, so it is counted (decision record 0008).
    client, h, task = setup
    assert patch(client, h, task["id"], title="original").json()["revision"] == 2


def test_u3_a_request_with_nothing_to_update_is_a_400_and_the_revision_stays(setup):
    client, h, task = setup
    for body in [{}, {"unknown": 1}, {"expected_revision": 1}]:
        r = patch(client, h, task["id"], **body)
        assert r.status_code == 400, body
        assert "at least one" in str(r.json())
    assert get(client, h, task["id"])["revision"] == 1


def test_u3_an_invalid_status_is_a_400_and_the_revision_stays(setup):
    client, h, task = setup
    for body in [{"status": "banana"}, {"title": ""}, {"title": None}, {"status": None}, {"description": "x" * 2001}]:
        assert patch(client, h, task["id"], **body).status_code == 400, body
    assert get(client, h, task["id"])["revision"] == 1


def test_a_refused_update_changes_nothing_not_even_the_fields_that_were_valid(client):
    h = sign_in(client)
    task = add_task(client, h, "finished", status="done")
    r = patch(client, h, task["id"], title="should not stick", status="todo")  # done -> todo is refused
    assert r.status_code == 409
    after = get(client, h, task["id"])
    assert after["title"] == "finished" and after["revision"] == 1


def test_a_past_due_date_is_refused_and_the_revision_stays(setup):
    client, h, task = setup
    assert patch(client, h, task["id"], due_date=day(-1)).status_code == 400
    assert get(client, h, task["id"])["revision"] == 1


def test_u4_clearing_the_description_means_sending_null(setup):
    client, h, task = setup
    now = patch(client, h, task["id"], description=None).json()
    assert now["description"] is None
    assert (now["title"], now["status"], now["revision"]) == ("original", "in_progress", 2)


def test_leaving_the_description_out_is_not_clearing_it(setup):
    client, h, task = setup
    assert patch(client, h, task["id"], status="done").json()["description"] == "original description"


def test_an_empty_string_is_a_description_not_a_clear(setup):
    client, h, task = setup
    assert patch(client, h, task["id"], description="").json()["description"] == ""


def test_u7_a_second_user_cannot_update_the_first_users_task(setup):
    client, h, task = setup
    other = sign_in(client, "other@example.com")
    r = patch(client, other, task["id"], title="mine now")
    assert r.status_code == 404
    assert get(client, h, task["id"]) == task  # not even the revision moved


def test_updates_one_after_another_count_up_1_2_3(setup):
    client, h, task = setup
    revisions = [patch(client, h, task["id"], title=f"v{n}").json()["revision"] for n in range(5)]
    assert revisions == [2, 3, 4, 5, 6]


# ---- UP-3: the same moment


def test_u5_25_updates_at_the_same_moment_none_is_lost(setup, engine):
    client, h, task = setup
    client.flight.peak = 0
    responses = fire_together([lambda n=n: patch(client, h, task["id"], title=f"title {n}") for n in range(N)])
    assert [r.status_code for r in responses] == [200] * N

    revisions = sorted(r.json()["revision"] for r in responses)
    assert revisions == list(range(2, N + 2)), "every revision from 2 to 26, each exactly once"

    final = get(client, h, task["id"])
    assert final["revision"] == N + 1  # 1 plus the number of successful updates
    # The winner is the request that was given the highest revision.
    last = next(r.json() for r in responses if r.json()["revision"] == N + 1)
    assert final["title"] == last["title"]
    assert client.flight.peak >= 2


def test_u5b_the_response_shows_the_revision_that_request_created_not_a_later_one(setup):
    # Each response must match the task as that update left it, even though other updates
    # finished a moment later. The title in a response and its revision go together.
    client, h, task = setup
    responses = fire_together([lambda n=n: patch(client, h, task["id"], title=f"title {n}") for n in range(N)])
    by_revision = {r.json()["revision"]: r.json()["title"] for r in responses}
    sent = {f"title {n}" for n in range(N)}
    assert set(by_revision.values()) == sent  # no response showed another request's title


def test_u6_a_title_change_and_a_status_change_at_the_same_moment_both_stay(client):
    h = sign_in(client)
    # Twenty tasks, each hit by the pair at once: 40 requests in the air together. One pair on its own
    # can get lucky and not overlap, so this is what makes the test fail every time without the lock.
    tasks = [add_task(client, h, f"task {n}", status="todo") for n in range(20)]
    calls = []
    for t in tasks:
        calls.append(lambda t=t: patch(client, h, t["id"], title="new title"))
        calls.append(lambda t=t: patch(client, h, t["id"], status="in_progress"))
    assert [r.status_code for r in fire_together(calls)] == [200] * 40
    for t in tasks:
        final = get(client, h, t["id"])
        assert (final["title"], final["status"]) == ("new title", "in_progress")
        assert final["revision"] == 3


def test_when_requests_change_the_same_field_the_highest_revision_wins(setup):
    client, h, task = setup
    responses = fire_together([lambda n=n: patch(client, h, task["id"], status=s) for n, s in enumerate(["todo", "in_progress", "done"] * 5)])
    assert [r.status_code for r in responses] == [200] * 15
    final = get(client, h, task["id"])
    winner = max((r.json() for r in responses), key=lambda t: t["revision"])
    assert final["revision"] == 16 and final["status"] == winner["status"]


def test_done_cannot_be_reopened_even_when_the_done_arrives_at_the_same_moment(client):
    # FR-8 is checked against the task as it is when the lock is taken. Without the lock, the
    # "reopen" could read "in progress", the "finish" could land, and the reopen would then undo it.
    h = sign_in(client)
    tasks = [add_task(client, h, f"t{n}", status="in_progress") for n in range(20)]
    calls = []
    for t in tasks:
        calls.append(lambda t=t: patch(client, h, t["id"], status="done"))
        calls.append(lambda t=t: patch(client, h, t["id"], status="todo"))
    responses = fire_together(calls)
    for index, t in enumerate(tasks):
        finish, reopen = responses[2 * index], responses[2 * index + 1]
        final = get(client, h, t["id"])
        # Either the reopen went first (then it is todo and the finish came after: done), or the
        # finish went first and the reopen was refused. Never "done" and then "todo".
        assert finish.status_code == 200
        assert final["status"] == "done"
        assert reopen.status_code in (200, 409)
        assert final["revision"] == (3 if reopen.status_code == 200 else 2)


# ---- UP-4: expected revision


def test_the_right_expected_revision_is_accepted(setup):
    client, h, task = setup
    r = patch(client, h, task["id"], title="ok", expected_revision=1)
    assert r.status_code == 200 and r.json()["revision"] == 2


def test_a_stale_expected_revision_is_a_409_and_changes_nothing(setup):
    client, h, task = setup
    patch(client, h, task["id"], title="someone else got here first")  # revision 2
    r = patch(client, h, task["id"], title="my change", expected_revision=1)
    assert r.status_code == 409 and "changed" in r.json()["message"]
    after = get(client, h, task["id"])
    assert after["title"] == "someone else got here first" and after["revision"] == 2


def test_an_expected_revision_from_the_future_is_also_a_409(setup):
    client, h, task = setup
    assert patch(client, h, task["id"], title="x", expected_revision=5).status_code == 409


def test_a_bad_expected_revision_is_a_400(setup):
    client, h, task = setup
    for bad in [0, -1, "abc", 1.5]:
        assert patch(client, h, task["id"], title="x", expected_revision=bad).status_code == 400, bad


def test_the_ownership_check_comes_before_the_revision_check(setup):
    client, h, task = setup
    other = sign_in(client, "other@example.com")
    assert patch(client, other, task["id"], title="x", expected_revision=99).status_code == 404


def test_u8_requests_with_the_same_expected_revision_exactly_one_succeeds(client):
    # 5 tasks, each hit by 10 requests that all say "I am changing revision 1": 50 requests at once.
    # On each task exactly one may win. (One task alone can get lucky without the lock.)
    h = sign_in(client)
    tasks = [add_task(client, h, f"task {n}") for n in range(5)]
    calls = [
        lambda t=t, n=n: patch(client, h, t["id"], title=f"title {n}", expected_revision=1)
        for t in tasks
        for n in range(10)
    ]
    responses = fire_together(calls)
    for index, t in enumerate(tasks):
        group = responses[index * 10 : index * 10 + 10]
        assert sorted(r.status_code for r in group) == [200] + [409] * 9
        winner = next(r.json() for r in group if r.status_code == 200)
        final = get(client, h, t["id"])
        assert final["revision"] == 2 and final["title"] == winner["title"]


def test_updates_with_and_without_expected_revision_mix_safely(setup):
    # UP-3 and UP-4 together: updates that do not send expected_revision always succeed and are
    # all counted; the ones that do are compare-and-set against whatever the revision is at that moment.
    client, h, task = setup
    calls = [lambda n=n: patch(client, h, task["id"], title=f"plain {n}") for n in range(10)]
    calls += [lambda n=n: patch(client, h, task["id"], title=f"guarded {n}", expected_revision=1) for n in range(10)]
    responses = fire_together(calls)
    ok = [r for r in responses if r.status_code == 200]
    assert all(r.status_code == 409 for r in responses if r.status_code != 200)
    assert [r.status_code for r in responses[:10]] == [200] * 10
    assert sorted(r.json()["revision"] for r in ok) == list(range(2, len(ok) + 2))
    assert get(client, h, task["id"])["revision"] == len(ok) + 1
