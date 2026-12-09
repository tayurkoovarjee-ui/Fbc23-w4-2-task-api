"""Week 5, part 1: creating a task safely (IK-1 to IK-5), on the real API and a real PostgreSQL.

C-1 to C-8 are the specified scenarios. The tests whose names say "same moment" send their requests
together (tests/api/concurrency.py) and are the ones that fail on code without the protection."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.repositories import tasks as tasks_module
from tests.api.concurrency import fire_together
from tests.api.helpers import day, new_key, sign_in, with_key

N = 25  # requests sent at the same moment


def count(engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def create(client, h, key, **body):
    return client.post("/tasks", json={"title": "Pay rent", **body}, headers=with_key(h, key))


# ---- IK-2: a repeat returns the original result


def test_c1_the_same_request_twice_makes_one_task_and_gives_the_same_answer(client, engine):
    h, key = sign_in(client), new_key()
    first, second = create(client, h, key), create(client, h, key)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert first.headers["Location"] == second.headers["Location"]
    assert count(engine, "tasks") == 1


def test_c2_the_repeat_gets_the_original_answer_not_the_current_state(client, engine):
    h, key = sign_in(client), new_key()
    original = create(client, h, key, description="first version").json()
    client.patch(f"/tasks/{original['id']}", json={"title": "Pay the rent"}, headers=h)

    repeat = create(client, h, key, description="first version")
    assert repeat.status_code == 201
    assert repeat.json() == original  # old title, old revision, old updated_at
    assert client.get(f"/tasks/{original['id']}", headers=h).json()["title"] == "Pay the rent"
    assert count(engine, "tasks") == 1


def test_a_repeat_still_gets_its_answer_after_its_due_date_has_passed(client, clock):
    h, key = sign_in(client), new_key()
    first = create(client, h, key, due_date=day(1))
    clock.set(clock.now() + timedelta(days=3))  # the due date is now in the past
    repeat = create(client, h, key, due_date=day(1))
    assert repeat.status_code == 201 and repeat.json() == first.json()


# ---- IK-3: same key, different content


def test_c3_the_same_key_with_a_different_title_is_a_422_and_changes_nothing(client, engine):
    h, key = sign_in(client), new_key()
    original = create(client, h, key).json()
    r = create(client, h, key, title="Something else")
    assert r.status_code == 422
    assert "different content" in r.json()["message"]
    assert count(engine, "tasks") == 1
    assert client.get(f"/tasks/{original['id']}", headers=h).json() == original


@pytest.mark.parametrize(
    "other",
    [{"description": "now with words"}, {"due_date": day(5)}, {"status": "done"}],
    ids=["description", "due_date", "status"],
)
def test_every_field_counts_as_content(client, other):
    h, key = sign_in(client), new_key()
    create(client, h, key)
    assert create(client, h, key, **other).status_code == 422


def test_a_title_that_differs_only_by_spaces_is_the_same_content(client, engine):
    # The title is trimmed before anything else, so "  Pay rent " is "Pay rent".
    h, key = sign_in(client), new_key()
    create(client, h, key)
    assert create(client, h, key, title="  Pay rent ").status_code == 201
    assert count(engine, "tasks") == 1


def test_leaving_a_field_out_is_the_same_as_sending_its_default(client, engine):
    h, key = sign_in(client), new_key()
    create(client, h, key)
    assert create(client, h, key, status="todo", description=None, due_date=None).status_code == 201
    assert count(engine, "tasks") == 1


# ---- IK-1: the key is required


def test_c4_no_header_and_a_header_that_is_not_a_uuid_are_400s_and_create_nothing(client, engine):
    h = sign_in(client)
    missing = client.post("/tasks", json={"title": "x"}, headers=h)
    assert missing.status_code == 400 and "required" in missing.json()["message"]
    for bad in ["", "abc", "12345", "not-a-uuid-at-all", str(uuid.uuid4())[:-1]]:
        r = client.post("/tasks", json={"title": "x"}, headers={**h, "Idempotency-Key": bad})
        assert r.status_code == 400, bad
        assert "UUID" in r.json()["message"]
    assert count(engine, "tasks") == 0 and count(engine, "idempotency_keys") == 0


def test_the_same_uuid_written_in_capitals_is_the_same_key(client, engine):
    h, key = sign_in(client), new_key()
    first = create(client, h, key)
    again = create(client, h, key.upper())
    assert again.json() == first.json() and count(engine, "tasks") == 1


# ---- IK-4: keys belong to the user


def test_c5_two_users_can_use_the_same_key_and_each_gets_their_own_task(client, engine):
    alice, bob, key = sign_in(client, "alice@example.com"), sign_in(client, "bob@example.com"), new_key()
    a = create(client, alice, key, title="alice's")
    b = create(client, bob, key, title="bob's")
    assert a.status_code == b.status_code == 201
    assert a.json()["id"] != b.json()["id"]
    assert (a.json()["title"], b.json()["title"]) == ("alice's", "bob's")
    assert count(engine, "tasks") == 2
    # and neither is handed the other's result when they repeat
    assert create(client, bob, key, title="bob's").json() == b.json()
    assert create(client, alice, key, title="alice's").json() == a.json()


def test_a_users_key_does_not_make_another_users_different_request_a_422(client):
    alice, bob, key = sign_in(client, "alice@example.com"), sign_in(client, "bob@example.com"), new_key()
    create(client, alice, key, title="alice's")
    assert create(client, bob, key, title="something else entirely").status_code == 201


# ---- IK-5: a failed attempt leaves nothing behind


def test_c6_an_invalid_create_does_not_use_up_the_key(client, engine):
    h, key = sign_in(client), new_key()
    assert create(client, h, key, title="").status_code == 400
    assert count(engine, "idempotency_keys") == 0
    assert create(client, h, key).status_code == 201
    assert count(engine, "tasks") == 1


def test_a_past_due_date_is_refused_and_does_not_use_up_the_key(client, engine):
    h, key = sign_in(client), new_key()
    assert create(client, h, key, due_date=day(-1)).status_code == 400
    assert count(engine, "idempotency_keys") == 0 and count(engine, "tasks") == 0
    assert create(client, h, key, due_date=day(1)).status_code == 201


def test_c7_a_create_that_fails_part_way_leaves_no_task_and_no_key(client, engine, monkeypatch):
    h, key = sign_in(client), new_key()

    # Make it fail at the worst moment: the task row has been written and the key has been claimed,
    # and only the last step (saving the answer with the key) is left. This is the step that, on
    # unprotected code, would be the difference between "a task and no key" and "nothing".
    def boom(task):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(tasks_module, "_snapshot", boom)
    with pytest.raises(RuntimeError):
        create(client, h, key)
    assert count(engine, "tasks") == 0
    assert count(engine, "idempotency_keys") == 0

    monkeypatch.undo()
    retry = create(client, h, key)
    assert retry.status_code == 201
    assert count(engine, "tasks") == 1 and count(engine, "idempotency_keys") == 1


def test_a_retry_after_a_failure_is_not_a_422_even_with_different_content(client):
    # The failed attempt left no key behind, so the key is free for any content.
    h, key = sign_in(client), new_key()
    assert create(client, h, key, title="").status_code == 400
    assert create(client, h, key, title="a different, valid title").status_code == 201


# ---- IK-2 again: different keys are different tasks


def test_c8_the_same_content_with_two_different_keys_makes_two_tasks(client, engine):
    h = sign_in(client)
    a, b = create(client, h, new_key()), create(client, h, new_key())
    assert a.status_code == b.status_code == 201 and a.json()["id"] != b.json()["id"]
    assert count(engine, "tasks") == 2


# ---- how long a key is remembered


def age_the_key(engine, key: str, hours: int) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE idempotency_keys SET created_at = now() - make_interval(hours => :h) WHERE key = :k"),
            {"h": hours, "k": key},
        )


def test_a_key_is_still_remembered_after_23_hours(client, engine):
    h, key = sign_in(client), new_key()
    first = create(client, h, key)
    age_the_key(engine, key, 23)
    assert create(client, h, key).json() == first.json() and count(engine, "tasks") == 1


def test_a_key_older_than_24_hours_counts_as_unused(client, engine):
    h, key = sign_in(client), new_key()
    first = create(client, h, key).json()
    age_the_key(engine, key, 25)
    again = create(client, h, key, title="a new request, a day later")
    assert again.status_code == 201 and again.json()["id"] != first["id"]
    assert count(engine, "tasks") == 2 and count(engine, "idempotency_keys") == 1


def test_the_response_has_revision_1(client):
    h = sign_in(client)
    assert create(client, h, new_key()).json()["revision"] == 1


# ---- the same moment (these are the ones that need the protection)


def test_c9_same_moment_same_key_makes_exactly_one_task(client, engine):
    # 8 different keys, each sent 6 times at the same moment: 48 requests in the air together.
    # With one key on its own, the first request can finish before the others have even started,
    # and unprotected code gets lucky. With 8 keys racing, it does not.
    h = sign_in(client)
    keys = [new_key() for _ in range(8)]
    calls = [lambda k=k: create(client, h, k, title=f"for key {k[:8]}") for k in keys for _ in range(6)]
    responses = fire_together(calls)
    assert [r.status_code for r in responses] == [201] * 48
    for index, k in enumerate(keys):
        group = responses[index * 6 : index * 6 + 6]
        assert all(r.json() == group[0].json() for r in group)  # all six got the same answer
    assert len({r.json()["id"] for r in responses}) == 8
    assert count(engine, "tasks") == 8  # one task per key, not one per request
    assert count(engine, "idempotency_keys") == 8
    assert client.flight.peak >= 2


def test_c10_same_moment_same_key_different_content_one_wins_and_the_rest_are_refused(client, engine):
    h, key = sign_in(client), new_key()
    responses = fire_together([lambda n=n: create(client, h, key, title=f"version {n}") for n in range(N)])
    codes = sorted(r.status_code for r in responses)
    assert codes == [201] + [422] * (N - 1)
    assert count(engine, "tasks") == 1
    winner = next(r for r in responses if r.status_code == 201).json()
    assert client.get(f"/tasks/{winner['id']}", headers=h).json()["title"] == winner["title"]


def test_c11_same_moment_different_keys_makes_one_task_each(client, engine):
    # The protection must not turn into a bottleneck that merges unrelated requests.
    h = sign_in(client)
    responses = fire_together([lambda n=n: create(client, h, new_key(), title=f"task {n}") for n in range(N)])
    assert [r.status_code for r in responses] == [201] * N
    assert len({r.json()["id"] for r in responses}) == N and count(engine, "tasks") == N


def test_c12_same_moment_two_users_same_key_makes_one_task_each(client, engine):
    alice, bob, key = sign_in(client, "alice@example.com"), sign_in(client, "bob@example.com"), new_key()
    calls = [lambda: create(client, alice, key, title="a")] * 10 + [lambda: create(client, bob, key, title="b")] * 10
    responses = fire_together(calls)
    assert [r.status_code for r in responses] == [201] * 20
    assert count(engine, "tasks") == 2
    assert {r.json()["title"] for r in responses[:10]} == {"a"} and {r.json()["title"] for r in responses[10:]} == {"b"}
