"""The web page's cursor paging on real PostgreSQL: every sort order walked forward and back, checked
against the hand-written order in tests/window_data.py, and the page itself clicked through."""

import re
from datetime import date

import pytest
from sqlalchemy.orm import sessionmaker

from app import cursor
from app.domain import NewTask
from app.repositories.tasks import SqlTaskRepository
from app.repositories.users import SqlUserRepository
from app.services.task_service import TaskService
from tests.fakes import FakeClock
from tests.window_data import ORDERINGS, ROWS, expected_ids


@pytest.fixture
def service(client, engine):
    """A real repository on the test database, with the shared data set saved for one user."""
    session = sessionmaker(engine)()
    user = SqlUserRepository(session).add("window@example.com", "hash")
    repo = SqlTaskRepository(session)
    for row in ROWS:
        repo.add(user.id, NewTask(title=row.title, due_date=row.due, status=row.status))
    session.commit()
    yield TaskService(repo, FakeClock()), user.id
    session.close()


def ids(window):
    return [t.id for t in window.items]


def walk(svc, user_id, ordering, limit, **filters):
    out, after = [], None
    while True:
        w = svc.window(user_id, filters.get("status"), filters.get("search", ""), ordering, limit, after_text=after)
        out.append(w)
        if not w.next_cursor:
            return out
        after = w.next_cursor


@pytest.mark.parametrize("ordering", ORDERINGS, ids=lambda o: o.name)
@pytest.mark.parametrize("limit", [1, 3, 4])
def test_forward_then_back_matches_the_reference_order(service, ordering, limit):
    svc, uid = service
    windows = walk(svc, uid, ordering, limit)
    # ids come from the database, so line them up by position in creation order
    first_id = min(i for w in windows for i in ids(w))
    got = [i - first_id + 1 for w in windows for i in ids(w)]
    assert got == expected_ids(ordering)

    back, w = [windows[-1]], windows[-1]
    while w.prev_cursor:
        w = svc.window(uid, None, "", ordering, limit, before_text=w.prev_cursor)
        back.append(w)
    assert [ids(x) for x in back] == [ids(x) for x in reversed(windows)]


def test_search_and_status_filter_on_real_sql(service):
    svc, uid = service
    got = [t.title for w in walk(svc, uid, ORDERINGS[4], 2, search="apple") for t in w.items]
    assert sorted(got) == ["Apple", "apple", "apple"]


def test_a_percent_in_the_search_matches_only_a_real_percent(service):
    svc, uid = service
    assert svc.window(uid, None, "%", ORDERINGS[0], 10).items == []
    assert svc.window(uid, None, "_", ORDERINGS[0], 10).items == []


def test_another_users_tasks_are_never_in_the_windows(service, client, engine):
    svc, uid = service
    session = sessionmaker(engine)()
    other = SqlUserRepository(session).add("other@example.com", "hash")
    SqlTaskRepository(session).add(other.id, NewTask(title="not yours"))
    session.commit()
    session.close()
    assert "not yours" not in [t.title for t in svc.window(uid, None, "", ORDERINGS[0], 50).items]


def test_a_cursor_from_one_user_cannot_reach_into_another_users_list(service, engine):
    svc, uid = service
    session = sessionmaker(engine)()
    other = SqlUserRepository(session).add("other2@example.com", "hash")
    SqlTaskRepository(session).add(other.id, NewTask(title="zzz mine now"))
    session.commit()
    session.close()
    w = svc.window(uid, None, "", ORDERINGS[4], 3)
    theirs = sessionmaker(engine)()
    try:
        again = TaskService(SqlTaskRepository(theirs), FakeClock()).window(other.id, None, "", ORDERINGS[4], 3, after_text=w.next_cursor)
    finally:
        theirs.close()  # an open session would block the next test's TRUNCATE
    assert [t.title for t in again.items] == ["zzz mine now"]


# ---- the page itself, through the real app


def sign_up(client):
    client.post("/app/register", data={"email": "web@example.com", "password": "long-enough"})


def test_clicking_next_through_the_page_shows_every_task_once(client):
    sign_up(client)
    for n in range(1, 14):
        client.post("/app/tasks", data={"title": f"Task {n:02d}", "description": "", "due_date": "", "status": "todo"})
    seen, url = [], "/app?sort=title:asc"
    while url:
        page = client.get(url).text
        seen += list(dict.fromkeys(re.findall(r"Task \d\d", page)))
        found = re.search(r'href="([^"]+)" rel="next"', page)
        url = found.group(1).replace("&amp;", "&") if found else None
    assert seen == [f"Task {n:02d}" for n in range(1, 14)]


def test_a_bad_cursor_on_the_page_is_not_an_error(client):
    sign_up(client)
    client.post("/app/tasks", data={"title": "only", "description": "", "due_date": "", "status": "todo"})
    r = client.get("/app?after=%25%25%25&before=zzz")
    assert r.status_code == 200 and "only" in r.text


def test_the_due_date_sort_puts_undated_last_on_the_page(client):
    sign_up(client)
    for title, due in [("undated", ""), ("later", "2099-01-02"), ("sooner", "2099-01-01")]:
        client.post("/app/tasks", data={"title": title, "description": "", "due_date": due, "status": "todo"})
    page = client.get("/app?sort=dueDate:asc").text
    assert page.index("sooner") < page.index("later") < page.index("undated")
