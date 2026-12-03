"""NR-1 through the real API and a real database."""

import pytest

from tests.api.helpers import add_task, day, sign_in


def titles(response) -> list[str]:
    return [t["title"] for t in response.json()["items"]]


def test_s1_page_two_with_limit_three_of_seven_tasks(client):
    h = sign_in(client)
    for n in range(1, 8):
        add_task(client, h, f"t{n}", due_date=day(n))

    r = client.get("/tasks?limit=3&offset=3", headers=h)

    assert r.status_code == 200
    assert titles(r) == ["t4", "t5", "t6"]
    assert r.json()["total"] == 7
    assert (r.json()["limit"], r.json()["offset"]) == (3, 3)


def test_s2_an_offset_past_the_end_gives_an_empty_page_and_the_right_total(client):
    h = sign_in(client)
    for n in range(7):
        add_task(client, h, f"t{n}")

    r = client.get("/tasks?offset=100", headers=h)

    assert r.status_code == 200
    assert r.json()["items"] == []
    assert r.json()["total"] == 7


@pytest.mark.parametrize("query", ["limit=0", "limit=51", "offset=-1"], ids=["limit 0", "limit 51", "offset -1"])
def test_s3_limit_and_offset_outside_their_range_are_a_400(client, query):
    h = sign_in(client)
    r = client.get(f"/tasks?{query}", headers=h)
    assert r.status_code == 400
    assert r.json()["errors"][0]["field"] == query.split("=")[0]


def test_the_defaults_are_ten_per_page_starting_at_zero(client):
    h = sign_in(client)
    for n in range(12):
        add_task(client, h, f"t{n}")

    body = client.get("/tasks", headers=h).json()

    assert len(body["items"]) == 10
    assert (body["limit"], body["offset"], body["total"]) == (10, 0, 12)


def test_e1_the_limits_themselves_are_accepted(client):
    h = sign_in(client)
    add_task(client, h, "only one")
    assert len(client.get("/tasks?limit=1", headers=h).json()["items"]) == 1  # the minimum
    assert client.get("/tasks?limit=50", headers=h).status_code == 200  # the maximum
    assert client.get("/tasks?offset=0", headers=h).status_code == 200  # the minimum


def test_e2_the_total_follows_the_status_filter(client):
    h = sign_in(client)
    for n in range(3):
        add_task(client, h, f"done {n}", status="done")
    for n in range(2):
        add_task(client, h, f"todo {n}")

    r = client.get("/tasks?status=done&limit=2", headers=h)

    assert len(r.json()["items"]) == 2
    assert r.json()["total"] == 3


def test_e3_the_total_counts_only_my_tasks(client):
    mine = sign_in(client, "me@example.com")
    theirs = sign_in(client, "them@example.com")
    for n in range(2):
        add_task(client, mine, f"mine {n}")
    for n in range(5):
        add_task(client, theirs, f"theirs {n}")

    r = client.get("/tasks", headers=mine)

    assert r.json()["total"] == 2
    assert all(t["title"].startswith("mine") for t in r.json()["items"])


def test_e8_pages_do_not_overlap_or_skip_when_tasks_share_a_due_date(client):
    h = sign_in(client)
    ids = [add_task(client, h, f"same day {n}", due_date=day(3))["id"] for n in range(5)]
    # Move the first task's due date away and back. Because the due date is indexed,
    # PostgreSQL writes a new index entry, so the task now sits after the others in
    # that group. Without a tie-break on id, it would be listed last. (Found by breaking
    # the code: with the tie-break removed, the first versions of this test still
    # passed, because nothing had disturbed the natural order. Changing only the title
    # was not enough either, since that update does not touch the index.)
    client.patch(f"/tasks/{ids[0]}", json={"due_date": day(4)}, headers=h)
    client.patch(f"/tasks/{ids[0]}", json={"due_date": day(3)}, headers=h)

    seen = []
    for offset in (0, 2, 4):
        seen += [t["id"] for t in client.get(f"/tasks?limit=2&offset={offset}", headers=h).json()["items"]]

    assert seen == ids  # every task exactly once, in a fixed order


@pytest.mark.parametrize(
    "query, field",
    [("limit=abc", "limit"), ("offset=1.5", "offset")],
    ids=["limit is text", "offset is a decimal"],
)
def test_e10_values_that_are_not_whole_numbers_are_a_400_naming_the_field(client, query, field):
    h = sign_in(client)
    r = client.get(f"/tasks?{query}", headers=h)
    assert r.status_code == 400
    assert r.json()["errors"][0]["field"] == field
