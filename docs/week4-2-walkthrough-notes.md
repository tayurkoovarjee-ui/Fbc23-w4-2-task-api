# Week 4.2 walkthrough notes

For me, for the Thursday review. The brief says a test I cannot explain does not count, so this is organised as "what would I say if asked".

## The 30-second version

I added four things to the Week 3 API: pages on the task list, no due dates in the past, an overdue list and a summary. Then I tested them in two ways: fast unit tests that use a fake repository and a fake clock, and API tests that go through the real app into a real PostgreSQL. The Docker build runs all of them and stops if one fails or coverage is under 80%. Current result: 106 tests, 96% coverage.

## Questions I should be ready for

**Why a clock object instead of `date.today()`?**
The rule "no due date before today" depends on today. If the service reads the real clock, I cannot test "yesterday is refused, today is accepted" without it breaking on some future day. The service is handed a `Clock`, so a test hands it a fake that says 2 December 2026 and only moves when the test calls `advance()`. (`app/clock.py`, `tests/fakes.py`, decision 0006.)

**What does "today" mean?**
The UTC date. Same answer on every machine. The cost: in South Africa, between 00:00 and 02:00 the UTC date is still yesterday, so a task due on my "yesterday" is accepted in that window. Two hours a day, and it errs on the side of accepting.

**Where does each rule live?**
- limit and offset ranges: the route (`Query(ge=1, le=50)`), because it is about the request, so it becomes a 400 before any service runs.
- past due dates, overdue, summary: the service, because they are business rules.
- the SQL for paging, overdue and counts: the repository.

**Why does `GET /tasks/overdue` come before `GET /tasks/{task_id}` in the router?**
FastAPI tries routes top to bottom. Below the id route, "overdue" would be read as a task id, fail to become a number and give a 400. Test E-7 checks this. Breaking it on purpose made 7 tests fail.

**How does the update rule work?**
Only a due date that is being *changed* is checked. If the request sends the date the task already has, or clears it, nothing is checked. Otherwise a late task could never be renamed or finished, and the web edit form (which resends every field) would break on it. (`TaskService.update`, tests E-5.)

**Why do some tests exist in both the unit and the API folders?**
The unit tests are fast and point at the broken line. But the fake repository has its own sorting and filtering, written by me, so it can agree with the service while the real SQL is wrong. The API tests run the real SQL. Break-it #2 shows it: sorting overdue the wrong way in SQL failed only the API test.

**How do the API tests get an overdue task if the API refuses past dates?**
They create it while the fake clock is 30 days earlier, when the date was still in the future, and then put the clock back. It is the same way it happens in real life: the task was fine when it was made, and time passed. (`clock_at` in `tests/api/helpers.py`.)

**How does the Docker build run the tests?**
Three stages. The `test` stage installs PostgreSQL, starts it, makes a throwaway database, runs `pytest` with coverage. `pytest` exits non-zero if a test fails or coverage is under 80%, so that `RUN` fails and the build stops. The `runtime` stage has `COPY --from=test ...`, which makes it depend on the test stage, so Docker cannot skip it. The final image has no tests and no PostgreSQL server. I have *not* seen this build run on a real Docker in my own environment, so I must run it myself and also try breaking a test to watch it fail.

**What does 96% coverage leave out?**
Only `app/` is measured. Not measured: tests, migrations, `scripts/`. Inside `app/`, the lines not run are mostly `app/db.py` (the real engine; the API tests swap in a test engine, so only starting the real app runs it).

**What did you find when you broke the code on purpose?**
Eight breaks, and seven were caught straight away. Number 3 (removing the id tie-break from the page query) was not: all tests still passed. The reason was that PostgreSQL happened to return equal rows in id order, and my first version of the test changed only a title, which does not touch the index. I changed the test to move one task's due date away and back. That writes a new index entry, and now the break fails the test.

**What did the AI do, and what did I do?**
The AI wrote the code, the tests and the documents and ran them. My job here is to understand them and to be able to explain and change them. The AI log says so, including the decisions the AI made where the brief left room.

## Test files, one line each

`tests/unit/test_task_service_nr.py` (the new requirements, service only)
- `s1`: page 2, limit 3, of 7 tasks gives tasks 4 to 6 and total 7.
- `s2`: an offset past the end gives an empty page and still total 7.
- `e2`: asking for `done` tasks two at a time gives 2 items and total 3, not 5.
- `s4`: due yesterday is refused. `a_refused_task_is_not_saved`: and nothing is stored.
- `s5`: due today is accepted (catches `<=`).
- `s6`: the title of a task whose date has passed can be changed.
- `e5` (four tests): same past date again is allowed; a future date moved into the past is refused; a past date changed to a different past date is refused; a past date can be cleared.
- `a_refused_update_leaves_the_task_as_it_was`: a refused update changes nothing, not even the title that came with it.
- `s7`: of four tasks only the unfinished one due yesterday is overdue.
- `s8`: two users each see only their own overdue tasks.
- `e6`: three overdue tasks added in a mixed order come back most overdue first.
- `e4`: a task due 1 December is not overdue at 23:59:59 and is overdue one second later.
- `s9`: no tasks gives all zeros.
- `s10`: 3 todo, 2 in progress, 1 done (past due, not overdue): overdue is 2, total 6, and the three add up.
- `e12`: the summary ignores another user's tasks.

`tests/api/` (real app, real PostgreSQL)
- `test_pagination.py`: S-1, S-2, S-3 (three bad values, each a 400 naming the field), the defaults (10 per page from 0), E-1 (limits themselves accepted), E-2 (filter shrinks the total), E-3 (total counts only mine), E-8 (pages do not overlap or skip, even after a task was disturbed), E-10 (text and decimals are a 400 naming the field).
- `test_due_dates.py`: S-4, S-5, S-6, moving a date into the past is a 400 and leaves the task alone, and the edit-form style update on a late task works.
- `test_overdue_and_summary.py`: S-7, S-8, ordering, S-9, S-10, E-7 (routes not read as ids), E-9 (summary overdue equals the length of the overdue list), and both endpoints need a token.
- `test_tasks_crud.py`: the Week 3 basics on real SQL, above all that another user can neither read, change nor delete my task.
- `test_auth_and_health.py`: duplicate email is a 409 in any letter case, wrong password and unknown email give the same 401, a made-up token is a 401, health is OK, and a 503 when the database does not answer.
- `test_web_pages.py`: the web page lists tasks from the real database; a past due date shows the error and saves nothing.

`tests/unit/test_security.py`, `test_clock.py`: the real Argon2 hasher and tokens (expired, wrong secret), and the real clock.

`tests/edge/`: the Week 3 tests (fakes through HTTP) plus E-11: when the repository fails with an error that contains a password, the caller gets a fixed 500 message and never the detail.

## What I did not do

- NR-5 (limiting sign-in attempts). Not attempted, and the README and AI log say so.
- The overdue list is not paged. The brief did not ask for it.
- No time zone setting.
