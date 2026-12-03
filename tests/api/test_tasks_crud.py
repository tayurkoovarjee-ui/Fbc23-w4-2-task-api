"""The Week 3 task rules, checked against real SQL.

The Week 3 tests used fakes for the database. These repeat the most important
ones (ownership above all) on the real thing, so a mistake in a WHERE clause shows up.
"""

from tests.api.helpers import add_task, sign_in


def test_a_created_task_can_be_read_back_with_its_defaults(client):
    h = sign_in(client)
    created = add_task(client, h, "  Padded title  ")

    r = client.get(f"/tasks/{created['id']}", headers=h)

    assert r.status_code == 200
    assert r.json()["title"] == "Padded title"  # trimmed
    assert r.json()["status"] == "todo"  # the default
    assert r.json()["description"] is None


def test_a_partial_update_changes_only_the_fields_that_were_sent(client):
    h = sign_in(client)
    task = add_task(client, h, "Old title", description="keep me", status="in_progress")

    r = client.patch(f"/tasks/{task['id']}", json={"title": "New title"}, headers=h)

    assert (r.json()["title"], r.json()["description"], r.json()["status"]) == ("New title", "keep me", "in_progress")


def test_a_done_task_cannot_go_back_to_todo(client):
    h = sign_in(client)
    task = add_task(client, h, "Finished", status="done")
    assert client.patch(f"/tasks/{task['id']}", json={"status": "todo"}, headers=h).status_code == 409


def test_delete_removes_the_task_and_a_second_delete_is_a_404(client):
    h = sign_in(client)
    task = add_task(client, h, "Temporary")
    assert client.delete(f"/tasks/{task['id']}", headers=h).status_code == 204
    assert client.get(f"/tasks/{task['id']}", headers=h).status_code == 404
    assert client.delete(f"/tasks/{task['id']}", headers=h).status_code == 404


def test_another_users_task_cannot_be_read_changed_or_deleted(client):
    owner = sign_in(client, "owner@example.com")
    intruder = sign_in(client, "intruder@example.com")
    task = add_task(client, owner, "Private")
    url = f"/tasks/{task['id']}"

    assert client.get(url, headers=intruder).status_code == 404
    assert client.patch(url, json={"title": "Hijacked"}, headers=intruder).status_code == 404
    assert client.delete(url, headers=intruder).status_code == 404
    # ...and it is still there, untouched, for its owner.
    assert client.get(url, headers=owner).json()["title"] == "Private"
