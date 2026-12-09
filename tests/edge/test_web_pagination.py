"""The Previous and Next buttons and the per-page menu on the web page, with the fakes swapped in
(no database). The page starts at 5 tasks; the "Tasks per page" menu offers 5, 10, 20, 30..."""

import os
import re

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost:5432/unused")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-123")

import pytest
from fastapi.testclient import TestClient

from app.dependencies import (
    get_clock,
    get_password_hasher,
    get_task_repository,
    get_token_service,
    get_user_repository,
)
from app.main import create_app
from tests.fakes import FakeClock, FakeHasher, FakeTaskRepository, FakeTokens, FakeUserRepository


@pytest.fixture
def client():
    app = create_app()
    users, tasks = FakeUserRepository(), FakeTaskRepository()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_task_repository] = lambda: tasks
    app.dependency_overrides[get_password_hasher] = lambda: FakeHasher()
    app.dependency_overrides[get_token_service] = lambda: FakeTokens()
    app.dependency_overrides[get_clock] = lambda: FakeClock()
    c = TestClient(app, follow_redirects=False)
    c.post("/app/register", data={"email": "a@example.com", "password": "long-enough"})
    return c


def add_many(client, count, status="todo", prefix="Task"):
    for n in range(1, count + 1):
        client.post("/app/tasks", data={"title": f"{prefix} {n:02d}", "description": "", "due_date": "", "status": status})


def link(page, rel):
    """The address of the Previous or Next link, or None."""
    found = re.search(rf'href="([^"]+)" rel="{rel}"', page)
    return found.group(1).replace("&amp;", "&") if found else None


def titles(page):
    return list(dict.fromkeys(re.findall(r"Task \d\d", page)))


def test_page_1_shows_5_tasks_with_a_next_link_and_no_previous_button(client):
    add_many(client, 25)
    page = client.get("/app?sort=title:asc").text
    assert titles(page)[:5] == [f"Task {n:02d}" for n in range(1, 6)] and "Task 06" not in page
    assert link(page, "next") and "Previous" not in page
    assert "sort=title%3Aasc" in link(page, "next")  # Next keeps the sort


def test_a_middle_page_has_both_buttons(client):
    add_many(client, 25)
    second = client.get(link(client.get("/app?sort=title:asc").text, "next")).text
    assert "Task 06" in second and "Task 10" in second and "Task 11" not in second
    assert link(second, "prev") and link(second, "next")


def test_previous_goes_back_to_exactly_the_page_before(client):
    add_many(client, 25)
    first = client.get("/app?sort=title:asc").text
    second = client.get(link(first, "next")).text
    back = client.get(link(second, "prev")).text
    assert titles(back) == titles(first)
    assert "Previous" not in back


def test_the_last_page_has_no_next_button(client):
    add_many(client, 12)
    page = client.get("/app?sort=title:asc&per_page=10").text
    last = client.get(link(page, "next")).text
    assert titles(last) == ["Task 11", "Task 12"]
    assert link(last, "prev") and link(last, "next") is None


def test_clicking_through_every_page_shows_every_task_once(client):
    add_many(client, 23)
    seen, url = [], "/app?sort=title:asc"
    while url:
        page = client.get(url).text
        seen += titles(page)
        url = link(page, "next")
    assert seen == [f"Task {n:02d}" for n in range(1, 24)]


def test_few_tasks_means_no_previous_or_next_buttons(client):
    add_many(client, 3)
    page = client.get("/app").text
    assert 'rel="next"' not in page and "Previous" not in page


def test_the_per_page_menu_is_in_the_filter_form_at_the_top_of_the_list(client):
    add_many(client, 3)
    page = client.get("/app").text
    form = page[page.index('class="filters"'):page.index("</form>", page.index('class="filters"'))]
    assert 'name="per_page"' in form and "Tasks per page" in form
    assert page.count("Tasks per page") == 1  # no second copy under the list
    assert page.index("Tasks per page") < page.index("Task 01")


def test_the_form_sends_itself_so_apply_is_only_for_pages_without_javascript(client):
    add_many(client, 3)
    page = client.get("/app").text
    assert "data-auto-submit" in page and '<script src="/static/filters.js"' in page
    assert re.search(r"<noscript>\s*<button[^>]*>Apply</button>\s*</noscript>", page)
    assert client.get("/static/filters.js").status_code == 200


def test_exactly_one_full_page_has_no_next(client):
    add_many(client, 5)
    assert link(client.get("/app").text, "next") is None


def test_the_menu_offers_5_10_then_every_ten_up_to_100_and_marks_the_chosen_one(client):
    add_many(client, 8)
    page = client.get("/app?per_page=20").text
    options = re.findall(r'<option value="(\d+)"( selected)?', page)
    assert [int(v) for v, _ in options] == [5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    assert [int(v) for v, sel in options if sel] == [20]


def test_a_bigger_page_size_shows_more_tasks(client):
    add_many(client, 25)
    assert len(titles(client.get("/app?sort=title:asc&per_page=20").text)) == 20


def test_a_page_size_that_is_not_in_the_menu_falls_back_to_5(client):
    add_many(client, 12)
    assert len(titles(client.get("/app?per_page=7").text)) == 5


def test_the_filter_and_the_search_carry_over_to_the_next_page(client):
    add_many(client, 8, status="todo", prefix="Task")
    add_many(client, 8, status="done", prefix="Other")
    page = client.get("/app?status=todo&q=task&sort=title:asc").text
    nxt = link(page, "next")
    assert "status=todo" in nxt and "q=task" in nxt
    assert "Other 0" not in client.get(nxt).text


def test_a_junk_cursor_in_the_address_shows_the_first_page(client):
    add_many(client, 8)
    page = client.get("/app?sort=title:asc&after=junk").text
    assert titles(page)[:5] == [f"Task {n:02d}" for n in range(1, 6)]


def test_a_cursor_from_another_sort_does_not_carry_over(client):
    add_many(client, 8)
    by_title = link(client.get("/app?sort=title:asc").text, "next")
    after = re.search(r"after=([^&]+)", by_title).group(1)
    page = client.get(f"/app?sort=dueDate:asc&after={after}").text
    assert titles(page)[0] == "Task 01"
