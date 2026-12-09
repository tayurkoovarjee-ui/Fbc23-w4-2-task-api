"""GET /tasks/cursor through the real API and a real PostgreSQL database.

The unit tests use a fake that sorts in Python. These check the actual SQL: the
"comes after" WHERE clause, the order, and the empty due dates."""

import pytest

from tests.api.helpers import add_task, day, sign_in


def ids(response) -> list[int]:
    return [t["id"] for t in response.json()["items"]]


def walk(client, headers, limit, extra=""):
    """Follow next_cursor to the end. Returns the response bodies, one per page."""
    pages, cursor = [], ""
    while True:
        r = client.get(f"/tasks/cursor?limit={limit}{extra}{cursor}", headers=headers)
        assert r.status_code == 200, r.text
        pages.append(r.json())
        if r.json()["next_cursor"] is None:
            return pages
        cursor = f"&cursor={r.json()['next_cursor']}"


def test_walking_every_page_gives_the_same_tasks_in_the_same_order_as_offset_paging(client):
    h = sign_in(client)
    for n in range(1, 24):
        add_task(client, h, f"t{n}", due_date=day(n % 5) if n % 4 else None)  # repeats, and some undated
    everything = [t["id"] for t in client.get("/tasks?limit=50", headers=h).json()["items"]]

    pages = walk(client, h, limit=4)

    assert [i for page in pages for i in (t["id"] for t in page["items"])] == everything
    assert [len(p["items"]) for p in pages] == [4, 4, 4, 4, 4, 3]


def test_tasks_sharing_a_due_date_are_not_repeated_or_skipped_across_pages(client):
    h = sign_in(client)
    for n in range(9):
        add_task(client, h, f"t{n}", due_date=day(3))

    pages = walk(client, h, limit=2)

    walked = [i for page in pages for i in (t["id"] for t in page["items"])]
    assert walked == sorted(walked) and len(set(walked)) == 9


def test_undated_tasks_come_last_and_the_cursor_can_start_inside_them(client):
    h = sign_in(client)
    add_task(client, h, "undated a")
    add_task(client, h, "dated", due_date=day(2))
    add_task(client, h, "undated b")
    add_task(client, h, "undated c")

    pages = walk(client, h, limit=1)

    assert [p["items"][0]["title"] for p in pages] == ["dated", "undated a", "undated b", "undated c"]


def test_a_new_task_added_between_pages_does_not_shift_the_next_page(client):
    # The reason for cursors. With offset paging, a task that sorts BEFORE the cursor pushes
    # everything down one place, so page 2 would repeat the last task of page 1.
    h = sign_in(client)
    for n in range(1, 7):
        add_task(client, h, f"t{n}", due_date=day(n))
    first = client.get("/tasks/cursor?limit=3", headers=h).json()

    add_task(client, h, "new, sorts first", due_date=day(0))
    second = client.get(f"/tasks/cursor?limit=3&cursor={first['next_cursor']}", headers=h).json()

    assert [t["title"] for t in second["items"]] == ["t4", "t5", "t6"]


def test_the_status_filter_applies_on_every_page(client):
    h = sign_in(client)
    for n in range(1, 8):
        add_task(client, h, f"t{n}", due_date=day(n), status="done" if n % 2 == 0 else "todo")

    pages = walk(client, h, limit=2, extra="&status=done")

    assert [t["title"] for p in pages for t in p["items"]] == ["t2", "t4", "t6"]


def test_the_last_page_has_a_null_next_cursor_and_an_empty_list_has_one_page(client):
    h = sign_in(client)
    assert client.get("/tasks/cursor", headers=h).json() == {"items": [], "limit": 10, "next_cursor": None}
    add_task(client, h, "only")
    body = client.get("/tasks/cursor?limit=1", headers=h).json()
    assert len(body["items"]) == 1 and body["next_cursor"] is None


def test_a_cursor_from_one_user_cannot_show_another_users_tasks(client):
    alice = sign_in(client, "alice@example.com")
    bob = sign_in(client, "bob@example.com")
    for n in range(4):
        add_task(client, alice, f"alice {n}", due_date=day(n))
    add_task(client, bob, "bob only", due_date=day(1))
    alices_cursor = client.get("/tasks/cursor?limit=2", headers=alice).json()["next_cursor"]

    r = client.get(f"/tasks/cursor?cursor={alices_cursor}", headers=bob)

    # Alice's position is applied to Bob's own list, so Bob sees his own task and none of Alice's.
    assert [t["title"] for t in r.json()["items"]] == ["bob only"]


@pytest.mark.parametrize("query", ["cursor=garbage", "cursor=e30", "limit=0", "limit=51", "status=banana"])
def test_bad_input_is_a_400(client, query):
    h = sign_in(client)
    assert client.get(f"/tasks/cursor?{query}", headers=h).status_code == 400


def test_the_offset_endpoint_is_unchanged(client):
    h = sign_in(client)
    add_task(client, h, "a")
    body = client.get("/tasks", headers=h).json()
    assert set(body) == {"items", "total", "limit", "offset"}


def test_a_token_is_required(client):
    assert client.get("/tasks/cursor").status_code == 401
