# Test plan (Week 4.2)

Written before the code, then updated as the tests were written. This is the final version. 106 tests in total.

Two kinds of test:

- **Unit** (`tests/unit/`): the service layer with a fake repository and a fake clock. No database, no network. They run in about a second.
- **API** (`tests/api/`): the real app through FastAPI's test client, against a real PostgreSQL database. They prove routing, validation, status codes and SQL work together.
- **Edge** (`tests/edge/`): the Week 3 tests that send HTTP requests with fakes plugged in (no database). Unchanged apart from their folder.

The split is deliberate: most rules are checked as unit tests because they are fast and pinpoint the broken line. The API tests repeat only the scenarios where the real SQL, the query string or the route order could be wrong in a way a fake cannot show.

## Specified scenarios

| ID | Requirement | Unit test | API test | What it proves |
|---|---|---|---|---|
| S-1 | NR-1 | yes | yes | Page 2 with limit 3 of 7 tasks returns tasks 4 to 6 and total 7. Catches a wrong offset or a total that counts only the page. |
| S-2 | NR-1 | yes | yes | An offset past the end gives an empty list, the right total and no error. |
| S-3 | NR-1 | no | yes | limit 0, limit 51 and offset -1 each return 400. The rule lives in the route's query validation, so a service test cannot see it. |
| S-4 | NR-2 | yes | yes | A due date of yesterday on create is refused (400). |
| S-5 | NR-2 | yes | yes | A due date of today is accepted (201). Catches `<=` where `<` was meant. |
| S-6 | NR-2 | yes | yes | Changing only the title of a task whose due date has passed works (200). |
| S-7 | NR-3 | yes | yes | Of four tasks, only the `todo` one due yesterday is overdue. Done tasks, future tasks and undated tasks are not. |
| S-8 | NR-3 | yes | yes | Two users with overdue tasks each see only their own. |
| S-9 | NR-4 | yes | yes | A user with no tasks gets zeros, not an error. |
| S-10 | NR-4 | yes | yes | Counts per status are right, overdue is right, and the three statuses add up to the total. |
| S-11, S-12 | NR-5 | not attempted | not attempted | NR-5 (stretch) is not part of this submission. |

## My own scenarios

| ID | Layer | Scenario | Bug it would catch |
|---|---|---|---|
| E-1 | API | limit 1 and limit 50 are accepted, and offset 0 is accepted | A boundary written as `>` instead of `>=`, or `<` instead of `<=`. S-3 only checks the values just outside. |
| E-2 | Unit and API | Status filter together with pagination: the total counts only the matching tasks | A total that ignores the filter, so a client shows page numbers that do not exist. |
| E-3 | API | Two users, pagination: the total counts only my tasks | A count query that forgot the owner condition (data from another user leaking as a number). |
| E-4 | Unit | A task due yesterday flips to overdue exactly when the clock passes midnight (23:59:59 then 00:00:00) | A task that stays "not overdue" until the next day, or one that is overdue on its due date. |
| E-5 | Unit and API | Update rules: moving a future due date into the past is refused, the same past date sent again is allowed, a different past date is refused, clearing it is allowed | The "unless the due date is not being changed" clause. The web edit form sends the old date back every time, so getting this wrong would break editing. |
| E-6 | Unit | Overdue order: most overdue first, with three overdue tasks added in a mixed order | Sorting the wrong way round. S-7 has only one overdue task, so it cannot show this. |
| E-7 | API | `GET /tasks/overdue` and `GET /tasks/summary` are not read as a task id | The new routes declared after `/tasks/{task_id}`, which would turn them into a 400 for "not a number". |
| E-8 | API | Pages do not overlap or skip when several tasks share a due date, even after one of them had its due date changed away and back | An order that is not fully decided. Without the id tie-break, the edited task drifts to the end of its group. The first version of this test did not catch that; breaking the code showed it, and the test was strengthened. |
| E-9 | API | The summary's overdue number equals the length of the overdue list | The two endpoints using different definitions of overdue. |
| E-10 | API | `limit=abc` and `offset=1.5` return 400 with the field named | Wrong types leaking through as a 500. |
| E-11 | Edge | The repository raises an unexpected error: the client gets a fixed 500 message with none of the internal detail | A failing database leaking its message to the caller. |

| E-12 | Unit | The summary ignores another user's tasks | A summary query without the owner condition. |

The brief asks for at least four. These twelve are the ones I can explain.

## Tests added after the first coverage report

The first full run (89 tests, 92%) showed code that no test touched. These were added, each for a reason:

| Test file | Why |
|---|---|
| `tests/api/test_tasks_crud.py` | The Week 3 ownership tests used a fake repository. This repeats them on real SQL: read, change and delete another user's task all give 404 and leave it untouched. |
| `tests/api/test_auth_and_health.py` | The unique email in the real database (409, also for a different letter case), the same 401 for an unknown email and a wrong password, a made-up token, and health when the database answers and when it does not (503). |
| `tests/api/test_web_pages.py` | The web page's list query is not the one the JSON API uses. Two tests run the pages on real SQL, including the past-date message on the form. |
| `tests/unit/test_security.py` | The real Argon2 hasher and the real token service (expiry, wrong secret). Every other test uses fakes for these. |
| `tests/unit/test_clock.py` | The real clock: timezone-aware, and "today" is the UTC date. |

## Existing tests (Week 3)

The 43 Week 3 tests stay and still pass. They moved into `tests/unit/` and `tests/edge/`, with no change to what they check.
