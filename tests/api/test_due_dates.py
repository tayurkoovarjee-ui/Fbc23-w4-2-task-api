"""NR-2 through the real API and a real database."""

from tests.api.helpers import add_task, clock_at, day, long_ago, sign_in, with_key


def test_s4_a_task_due_yesterday_is_a_400(client):
    h = sign_in(client)
    r = client.post("/tasks", json={"title": "late", "due_date": day(-1)}, headers=with_key(h))
    assert r.status_code == 400
    assert "earlier than today" in r.json()["message"]
    assert client.get("/tasks", headers=h).json()["total"] == 0  # and nothing was saved


def test_s5_a_task_due_today_is_a_201(client):
    h = sign_in(client)
    r = client.post("/tasks", json={"title": "today", "due_date": day(0)}, headers=with_key(h))
    assert r.status_code == 201
    assert r.json()["due_date"] == day(0)


def test_s6_the_title_of_a_task_whose_due_date_has_passed_can_be_changed(client, clock):
    h = sign_in(client)
    with clock_at(clock, long_ago(clock)):
        task = add_task(client, h, "Old title", due_date=day(-1))  # fine back then

    r = client.patch(f"/tasks/{task['id']}", json={"title": "New title"}, headers=h)

    assert r.status_code == 200
    assert r.json()["title"] == "New title"
    assert r.json()["due_date"] == day(-1)


def test_moving_a_due_date_into_the_past_is_a_400(client):
    h = sign_in(client)
    task = add_task(client, h, "Later", due_date=day(5))
    r = client.patch(f"/tasks/{task['id']}", json={"due_date": day(-1)}, headers=h)
    assert r.status_code == 400
    assert client.get(f"/tasks/{task['id']}", headers=h).json()["due_date"] == day(5)  # unchanged


def test_e5_the_edit_form_style_update_works_on_a_late_task(client, clock):
    # The web form sends every field back, including the old due date.
    h = sign_in(client)
    with clock_at(clock, long_ago(clock)):
        task = add_task(client, h, "Old", due_date=day(-1))

    r = client.patch(f"/tasks/{task['id']}", json={"title": "Renamed", "due_date": day(-1)}, headers=h)

    assert r.status_code == 200
