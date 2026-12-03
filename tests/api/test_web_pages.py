"""The web pages (under /app) against the real database.

The web tests in tests/edge use fakes. These two make sure the pages also work on
real SQL, since the page list query is not the one the JSON API uses.
"""

from tests.api.helpers import day


def sign_up(client):
    client.post("/app/register", data={"email": "web@example.com", "password": "long-enough"})


def test_a_task_added_on_the_page_is_listed_from_the_database(client):
    sign_up(client)
    client.post("/app/tasks", data={"title": "Buy milk", "description": "", "due_date": "", "status": "todo"})

    page = client.get("/app")

    assert page.status_code == 200
    assert "Buy milk" in page.text


def test_a_past_due_date_on_the_page_shows_the_error_and_saves_nothing(client):
    sign_up(client)

    r = client.post("/app/tasks", data={"title": "Late one", "description": "", "due_date": day(-1), "status": "todo"})

    assert r.status_code == 400
    assert "earlier than today" in r.text
    assert "Late one" not in client.get("/app").text  # a fresh look at the list: it is not there
