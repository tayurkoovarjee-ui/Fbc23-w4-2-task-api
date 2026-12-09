# Task API

A REST API for a task tracker with user accounts, plus a small web app on top of it. It is written in Python with FastAPI, stores its data in PostgreSQL, and runs in Docker Compose.

You only need Docker installed to run it.

## Quick start

From the project folder (the one that contains `docker-compose.yml`):

```
cp .env.example .env
docker compose up --build
```

On Windows PowerShell, the first line is `copy .env.example .env`.

Before the second command, open `.env` and set two values:

- `POSTGRES_PASSWORD`: letters and numbers only. It ends up inside a database address, so avoid `@ : / # ? %`.
- `JWT_SECRET`: at least 32 characters. In PowerShell, run `[guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")` and paste what it prints. On macOS or Linux, use `openssl rand -hex 32`.

Every value in `.env` is plain text. Do not put a `$` in any of them, and paste the result of a command, not the command itself. Docker reads `$` as a variable.

The first build takes a few minutes, and the build also runs the whole test suite (about a minute extra, see Tests below). If a test fails, the build stops and no image is made. The app is ready when the log shows `Application startup complete`. Then open:

| Address | What it is |
|---|---|
| http://localhost:8000/app | the web app |
| http://localhost:8000/docs | interactive API documentation |
| http://localhost:8000/health | health check |

The API container runs the database migrations every time it starts, so the tables are created on an empty database with no manual steps. The data lives in a named Docker volume, `pgdata`, so it survives `docker compose down` and a restart.

To stop: press `Ctrl+C`, then run `docker compose down`.

## Demo data

In a second terminal, in the same folder:

```
docker compose exec api python -m scripts.seed
```

This creates two users, `alice@example.com` and `bob@example.com`, with a few tasks each. The last line it prints is the password it used (`password123` by default).

To choose the password yourself (8 or more characters):

```
docker compose exec -e SEED_PASSWORD=MyPassword99 api python -m scripts.seed
```

The seed skips any user that already exists, and it leaves their password alone. To replace the demo users, wipe the database first with `docker compose down -v`.

### Lots of tasks, to try out paging

`scripts/seed_bulk.py` adds 100 sample tasks to `alice@example.com`. Run the seed first, so that she exists:

```
docker compose exec api python -m scripts.seed_bulk
docker compose exec api python -m scripts.seed_bulk 250     # a different number
```

Every fourth task has no due date. The rest are due today or within the next 29 days, and the statuses rotate between todo, in progress and done. It uses the same repository code as the API, so the tasks are saved the same way. Running it twice adds twice. To start clean, run `docker compose down -v` and seed again. `scripts/` is copied into the image, so if the script is not found after you add it, rebuild with `docker compose up --build -d`.

## Using it

**The web app** (`/app`) is the Week 2 task tracker rebuilt as server-rendered pages. You can register, sign in, and add, edit, complete and delete tasks. You can filter by status, search by title or description, and sort. It uses the same services and the same validation as the API, and it lives in `app/web/` so the API does not depend on it.

The task list is paged. It starts at 5 tasks a page, with **Previous** and **Next** buttons (Previous is hidden on the first page, Next on the last) and a **Tasks per page** menu (5, 10, 20, 30 and on up to 100) in the filter row at the top. There is no Apply button: changing the status, the sort or the page size sends the form by itself (`app/web/static/filters.js`), and the search box sends when you press Enter or click away. With JavaScript off, an Apply button appears instead. The page links keep your filters, search, sort and page size. The page pages by cursor, in SQL: each Next or Previous link carries the last (or first) task on screen, and the database jumps to that place in an index instead of counting rows. Because of that the page shows no page numbers and no total. Every sort in the menu works with it, and a link from one sort is ignored under another.

**The API** can be tried from `/docs`. Register, sign in, copy the `access_token` from the response, click **Authorize** and paste it. After that every task endpoint works.

**Postman**: import `postman/task-api.postman_collection.json` and run the whole collection from top to bottom, with the API already running. It has 31 requests and 53 tests. Every endpoint has a success test and most have a failure test. The requests depend on each other (the token and the task id are saved by earlier ones), so run the whole collection rather than single requests.

## Tests

285 tests in three folders. The number passing is printed at the end of every pytest run. The plan, written before the code and updated since, is in [docs/test-plan.md](docs/test-plan.md).

| Folder | Kind | Database? | What it covers |
|---|---|---|---|
| `tests/unit/` | unit tests on the service layer, with a fake repository and a fake clock | no | the business rules: paging, due dates, overdue, summary, ownership, FR-8, the password hasher and tokens, the web page-cutting helpers, and `app/db.py` (with a spy in place of the database) |
| `tests/edge/` | the app over HTTP with the fakes plugged in (the Week 3 tests) | no | validation errors, 401, response shape, the web pages (including the Previous and Next buttons and the page-size menu), a failing repository |
| `tests/api/` | the real app through FastAPI's test client | **real PostgreSQL** | routing, validation, status codes and SQL working together, including every scenario S-1 to S-10, and the real engine and session in `app/db.py` |

### Run the tests on your machine (without building the Docker image)

You need Python 3.13. The tests in `tests/unit` and `tests/edge` need nothing else. The API tests need a PostgreSQL database that is **only for tests**: every test starts by emptying the tables, and the test setup refuses to run against a database whose name does not contain `test`.

```
python -m venv .venv
.venv\Scripts\activate          # macOS or Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
```

Get a test database in one of two ways:

- **PostgreSQL already installed:** create an empty database called `taskdb_test` and note its address.
- **Only Docker installed:** start a throwaway database container (this does not build the API image):
  ```
  docker run --name taskdb-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=taskdb_test -p 5433:5432 -d postgres:16
  ```
  Its address is `postgresql+psycopg://postgres:test@localhost:5433/taskdb_test`. Remove it later with `docker rm -f taskdb-test`.

Tell the tests where it is, then run them:

```
$env:TEST_DATABASE_URL = "postgresql+psycopg://postgres:test@localhost:5433/taskdb_test"     # PowerShell
export TEST_DATABASE_URL="postgresql+psycopg://postgres:test@localhost:5433/taskdb_test"     # macOS or Linux

pytest
```

If `TEST_DATABASE_URL` is not set, the API tests **fail** with a message saying so. They do not skip, because a skipped test looks like a pass.

Handy variations:

```
pytest tests/unit tests/edge --no-cov    # fast, no database needed
pytest tests/api/test_pagination.py --no-cov
pytest -k overdue --no-cov
```

`--no-cov` is needed when you run only some tests, because a partial run covers less than 80% and would otherwise be reported as a failure.

Each test builds its own data (the API tests empty the tables first, and the unit tests build a fresh fake), so the tests pass in any order and pass again on a second run.

### How the Docker build runs the tests

The `Dockerfile` has three stages:

1. `base`: Python and the working folder.
2. `test`: installs PostgreSQL (in this stage only), installs `requirements-dev.txt`, copies the app and the tests, and runs `scripts/run-tests.sh`. That script starts the PostgreSQL it just installed, makes a throwaway test database, and runs `pytest` with coverage. If any test fails, or coverage is below 80%, `pytest` exits with an error, the `RUN` step fails, and **the build stops**.
3. `runtime`: the small image that runs the API. It contains a `COPY --from=test` line, which makes it depend on the test stage, so Docker cannot skip the tests. The final image has no tests and no PostgreSQL server.

So `docker compose up --build` and `docker compose build` both run the tests first. To see the test output, use `docker compose build --progress=plain api`. To run only the tests as a build: `docker build --target test --progress=plain .`

### Reading the coverage report

Every `pytest` run ends with a table like this (the numbers are from the last full run):

```
Name                            Stmts   Miss  Cover   Missing
app/db.py                          14      0   100%
app/services/task_service.py       48      1    98%   78
app/repositories/users.py          27      3    89%   25-29
app/web/routes.py                 142     15    89%   50, 58-60, 66-68, 73, 177-183, 196-197, 203-204, 208
...
TOTAL                             817     25    97%
Required test coverage of 80.0% reached. Total coverage: 96.76%
```

- **Stmts** is the number of lines that can run, **Miss** is how many no test ran, **Missing** lists those line numbers.
- The floor is **80% line coverage**, set in `.coveragerc` (`fail_under = 80`). Below it, `pytest` exits with an error and the build fails.
- `pytest` also writes an HTML version to `htmlcov/index.html`. Open it in a browser and click a file to see each line coloured green (ran) or red (never ran).

**What is measured, and what is left out.** Only the `app/` folder. Left out, and why: `tests/` (the tests themselves, which the brief says not to count), `migrations/` (Alembic scripts, the same), and `scripts/` (`seed.py`, `seed_bulk.py` and the start script: one-off helpers, not part of the running API). Nothing inside `app/` is excluded.

**Parts that are not covered, and why.** The two lowest files are at 89%:

- `app/web/routes.py`, lines 50, 58-60, 66-68, 73, 177-183, 196-197, 203-204 and 208. These are the sign-in and register form pages, the error branches of signing in on the web page (a bad form, and a wrong password), and the edit page and some of its error branches. The API versions of the same rules (FR-1, FR-2, FR-6) are tested thoroughly, and the web pages call the same services, but the page code that shows these cases has no test of its own yet.
- `app/repositories/users.py`, lines 25-29. This is the `IntegrityError` branch in `add`: two sign-ups with the same email at the very same moment, where the database's unique constraint is the final guard. The normal duplicate email (FR-1, 409) is tested, but the race is hard to cause on purpose in a test, so this branch is not run.

**A part that used to be uncovered.** `app/db.py` was at 71% (lines 15, 26 and 36-37: the real engine, the session factory and the real session dependency), because the API tests swap in their own engine and session. It is now covered by two small files. `tests/unit/test_db_setup.py` checks, with no database, that the engine is built from `DATABASE_URL` with `pool_pre_ping` and a 3 second connect timeout, that the session factory keeps objects usable after a commit, and that `get_session` closes the session afterwards, including when the route raises an error. `tests/api/test_db_real_session.py` points `db.py` at the test database and runs a query through the real session.

### Break it on purpose

For each row, I changed one thing in the code, ran the whole suite, saw which tests failed, then put the code back.

| # | What I broke | Tests that failed | What I learned |
|---|---|---|---|
| 1 | The past-date check: `<` changed to `<=` | `test_s5_a_task_due_today_is_a_201` (API) and `test_s5_creating_a_task_due_today_is_accepted` (unit) | S-5 is what separates "earlier than today" from "today or earlier". It caught the off-by-one in both layers. |
| 2 | The overdue query sorted the wrong way (`asc` to `desc`) in SQL only | only `test_the_most_overdue_task_comes_first` (API) | The unit test did not fail, because the fake repository has its own sort. Only the API test, running real SQL, can catch a mistake in the SQL. That is the reason to have both kinds. |
| 3 | Removed the `id` tie-break from the page query | **nothing failed the first time** | A gap. The test for tasks sharing a due date passed anyway, because PostgreSQL happened to return them in id order. I changed the test to move one task's due date away and back, which makes PostgreSQL write a new index entry. Now this break fails `test_e8_pages_do_not_overlap_or_skip_when_tasks_share_a_due_date`. |
| 4 | The page total counted only the page (`len(items)`) | S-1, S-2 and E-2, in both layers (7 tests) | The total has to be counted before the page is cut out. |
| 5 | Removed "status is not done" from the overdue conditions | S-7, S-10 and E-9 (API) | A finished task must never be overdue. S-10 includes a done task with a past due date for this reason. |
| 6 | The page total ignored the status filter | `test_e2_the_total_follows_the_status_filter` (API) | Without E-2 a client would show page numbers that do not exist when filtering. |
| 7 | The due date was checked on every update, even when unchanged | `test_e5_sending_the_same_past_due_date_again_is_not_a_change` (unit) and `test_e5_the_edit_form_style_update_works_on_a_late_task` (API) | The "unless the due date is not being changed" clause. The web edit form resends the old date every time, so this would have broken editing any late task. |
| 8 | `/tasks/overdue` and `/tasks/summary` declared below `/tasks/{task_id}` | 7 tests (all the NR-3 and NR-4 API tests) | FastAPI tries routes in order, so "overdue" was read as a task id and answered 400. The order of the routes is part of the behaviour. |

## Configuration

Everything that changes between machines is an environment variable. `.env.example` is committed. `.env` is not.

| Variable | Needed | What it does |
|---|---|---|
| `POSTGRES_USER` | yes | database user (Compose creates it) |
| `POSTGRES_PASSWORD` | yes | that user's password |
| `POSTGRES_DB` | yes | database name |
| `JWT_SECRET` | yes | signs the tokens. At least 32 characters |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | no | token lifetime. Default 60 |
| `LOG_LEVEL` | no | default `INFO` |
| `DATABASE_URL` | only without Docker | inside Compose it is built from the three `POSTGRES_` values |

If a required value is missing, the API stops at startup and names it.

## Endpoints

| Method | Path | Token | Requirement |
|---|---|---|---|
| GET | `/health` | no | FR-9 |
| POST | `/auth/register` | no | FR-1 |
| POST | `/auth/login` | no | FR-2 |
| POST | `/tasks` | yes | FR-3 |
| GET | `/tasks?status=&limit=&offset=` | yes | FR-4, NR-1 |
| GET | `/tasks/cursor?status=&limit=&cursor=` | yes | extra: paging for long lists |
| GET | `/tasks/overdue` | yes | NR-3 |
| GET | `/tasks/summary` | yes | NR-4 |
| GET | `/tasks/{id}` | yes | FR-5 |
| PATCH | `/tasks/{id}` | yes | FR-6, FR-8 |
| DELETE | `/tasks/{id}` | yes | FR-7 |

Send the token as `Authorization: Bearer <token>`.

**New in Week 4.2**

- **Pagination (NR-1).** `GET /tasks` takes `limit` (default 10, 1 to 50) and `offset` (default 0, 0 or more), and answers with a page instead of a bare list:
  ```json
  {"items": [ ...tasks... ], "total": 7, "limit": 3, "offset": 3}
  ```
  `total` is the number of tasks that match the status filter, so a client can work out the pages: `ceil(total / limit)`. The order is still soonest due date first, tasks without a date last, with the id deciding ties. A `limit` or `offset` outside its range, or not a whole number, is a 400 that names the field.
- **Cursor paging (an extra, not in the brief).** `GET /tasks/cursor` pages through the same list, in the same order, but by position instead of by count. It takes `status`, `limit` (default 10, 1 to 50) and `cursor`, and answers:
  ```json
  {"items": [ ...tasks... ], "limit": 3, "next_cursor": "eyJkIjoiMjAyNi0xMi0wNSIsImkiOjR9"}
  ```
  Leave `cursor` out for the first page. To get the next page, send the `next_cursor` you were given as `?cursor=`. When `next_cursor` is `null` that was the last page. There is no `total` and no `offset`: not counting the rows is what makes it fast. `GET /tasks` is untouched, so NR-1 works as before.

  *What a cursor is.* The last task you saw: its due date and id, as JSON in URL-safe base64. Treat it as opaque. It is not signed. It only says where to carry on from, and every query still filters on the signed-in user's id, so a made-up cursor cannot show another user's tasks. A cursor this API did not make (cut short, edited, not base64) is a 400 with `{"message": "Invalid cursor"}`.

  *Why it is faster on a long list.* Offset paging makes the database find and drop every row before the page. Cursor paging asks for "the tasks after this one" and the database jumps to that place in an index. It needs the index `ix_tasks_user_id_due_date_id` on `(user_id, due_date, id)`, which migration `0002` creates (and which replaces the shorter `(user_id, due_date)` index). The code asks for `limit + 1` rows to learn whether a next page exists, and runs the tasks with a due date first and the undated ones after them, because a plain `OR` condition reads the whole index from the start (I tried that first and measured it).

  *Measured here*, on 1,000,000 tasks for one user in PostgreSQL 16, best of three, one page of 10 (milliseconds):

  | Position in the list | `GET /tasks` (offset, with its count) | `GET /tasks/cursor` |
  |---|---|---|
  | start | 59 | 1.9 |
  | 100,000 | 76 | 1.0 |
  | 500,000 | 302 | 1.8 |
  | 899,990 | 446 | 2.3 |
  | 950,000 | 587 | 1.4 |

  Both ways returned the same 10 tasks at every position. These are timings from one machine, for the repository calls only (not the whole HTTP request), so read them as a comparison and not as a promise.

  *What you give up.* You cannot jump to page 40, and there is no page count. It suits "load more" and infinite scrolling. The web app pages by cursor too, with its own sort-aware cursor (see Using it).
- **No due dates in the past (NR-2).** Creating a task with a due date before today is a 400. Updating a task is a 400 only if the due date is being changed to a date before today. Sending the due date it already has, or clearing it, is fine, so a late task can still be renamed or finished. "Today" is the date in UTC, see [decision 0006](docs/decisions/0006-the-clock-and-today.md).
- **Overdue (NR-3).** `GET /tasks/overdue` returns the signed-in user's tasks with a due date before today and a status that is not `done`, most overdue first. A plain list, not paged. Tasks with no due date are never overdue.
- **Summary (NR-4).** `GET /tasks/summary` returns `{"todo": 3, "in_progress": 2, "done": 1, "overdue": 2, "total": 6}`. A user with no tasks gets zeros. `todo + in_progress + done = total`. `overdue` is counted across those, so it is not part of the sum.
- **Paging in the web app** (not part of the brief). `GET /app` takes `per_page` (5, 10, 20, 30 and on by tens up to 100), the existing `status`, `q` and `sort`, and one of `after` or `before`, which are cursors the Next and Previous links fill in, for example `/app?status=done&per_page=20&after=...`. A `per_page` that is not on the list becomes 5, and a cursor that is junk, or was made under another sort, or that points past the end, shows the first page. The page quietly corrects these where the API returns a 400. The cursor holds the sort, the value and the id of one task. It is unsigned, and every query filters on the signed-in user.
- **NR-5** (limiting sign-in attempts, the stretch goal) was not attempted.

Status codes: 201 created, 200 ok, 204 deleted, 400 invalid input, 401 missing or bad token or wrong credentials, 404 not found (also for another user's task), 409 conflict (email already registered, or a done task moved back to todo), 503 database unreachable.

Validation errors name each bad field:

```json
{"message": "Validation failed", "errors": [{"field": "title", "message": "String should have at least 1 character"}]}
```

Every other error is `{"message": "..."}`. A server fault returns `{"message": "Internal server error"}`, and the details go to the log only.

## How a request flows

```
request -> logging middleware -> route (body is validated here) -> service -> repository -> PostgreSQL
```

- Routes read the request and call a service. They hold no rules and no SQL.
- Services hold the business rules, such as FR-8. They know nothing about HTTP or SQL.
- Repositories are the only place with SQL. Every task query filters on the owner's id.
- Dependencies are passed in with FastAPI's `Depends`. `app/dependencies.py` is the wiring.

## Project layout

```
app/
  main.py             entry point: builds the app
  config.py           settings from environment variables
  clock.py            the Clock the services are given (real: UTC, tests: fake)
  cursor.py           turns a position in the task list into cursor text, and back
  dependencies.py     the Depends() wiring
  routers/            HTTP routes: auth, tasks, health
  services/           business rules
  repositories/       all SQL, plus the Protocols the services depend on
  schemas.py          request and response validation
  models.py           table definitions
  security.py         password hashing (Argon2id) and tokens (JWT)
  errors.py           business errors
  error_handlers.py   turns errors into responses
  middleware.py       request logging
  web/                the web app: routes, templates, stylesheet
migrations/           Alembic migrations
scripts/              seed.py, seed_bulk.py, start.sh
tests/
  unit/               service tests (fake repository, fake clock)
  edge/               HTTP tests with fakes, no database
  api/                HTTP tests against a real PostgreSQL
  fakes.py            the fakes
scripts/run-tests.sh  what the Docker build runs
.coveragerc           what coverage measures, and the 80% floor
pytest.ini            runs coverage on every pytest run
postman/              the Postman collection
docs/                 decisions, mapping table, cut list, AI log, walkthrough
Dockerfile            three stages: base, test (runs the tests), runtime
docker-compose.yml
```

## Database and migrations

The schema comes from Alembic migrations in `migrations/versions/`. `scripts/start.sh` runs `alembic upgrade head` before it starts the server, and if a migration fails the container exits instead of serving requests.

Migration `0002` replaces the `(user_id, due_date)` index with `(user_id, due_date, id)`, which matches the order the task list is read in and is what cursor paging relies on. Migration `0003` adds `(user_id, created_at, id)` for the web page's default newest-first order. The title and status sorts have no index of their own, and the search uses `ILIKE`, so those two scan the user's rows; that is fine for one person's tasks.

The rules are also in the database, not only in Python: the status check, the not-blank title check, the unique email and the foreign key from tasks to users.

To rebuild from an empty database:

```
docker compose down -v
docker compose up --build
```

`down -v` deletes the volume, and with it all data.

## Running without Docker

Start a local PostgreSQL 16 and create a database. Put `DATABASE_URL` and `JWT_SECRET` in `.env`, then:

```
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload
```

## Troubleshooting

**The build stops during the test stage**
That is the point of it: a test failed, or coverage dropped under 80%. Read the pytest output just above the error (use `docker compose build --progress=plain api` to see all of it), fix the test or the code, and build again.

**`alice@example.com does not exist. Run: python -m scripts.seed`**
`seed_bulk.py` adds tasks to alice, so she has to exist first. Run `docker compose exec api python -m scripts.seed`, then the bulk script. If the error is `No module named scripts.seed_bulk`, the file is not in the image: check that it is in `scripts/` and rebuild with `docker compose up --build -d`.

**`TEST_DATABASE_URL is not set`**
The API tests need a database of their own. See "Run the tests on your machine" in Tests.

**`no configuration file provided: not found`**
You are in the wrong folder. Run `dir` (or `ls`) and make sure you can see `docker-compose.yml`.

**`password authentication failed for user "taskuser"`**
The `pgdata` volume was created earlier with a different password. Postgres only sets the password the first time it creates the database, so it ignores a changed `POSTGRES_PASSWORD`. Run `docker compose down -v` and start again. Do this every time you change that value.

**`The "_" variable is not set` warnings**
Some value in `.env` contains `$_`, usually because a command was pasted instead of its result. Run `findstr /C:"$" .env` to find the line and replace the value with plain text.

**"Invalid email or password" for a demo user**
That message is the same whether the user does not exist or the password is wrong. Check that the user exists with `docker compose exec db psql -U taskuser -d taskdb -c "select id, email from users;"`. If the list is empty, run the seed. If the user is there, the password is whatever they were created with. See Demo data above.

**`port is already allocated`**
Something else is using port 8000. Close it, or change `"8000:8000"` in `docker-compose.yml` to `"8001:8000"` and use port 8001 in the addresses above.

**`exec ./scripts/start.sh: no such file or directory`**
Windows changed the line endings of `start.sh`. The `.gitattributes` file prevents this for git checkouts. If you copied files by hand, extract the zip again instead.

**Postman: "Could not send request"**
The API is not running. Check http://localhost:8000/health.

## More documentation

All in `docs/`:

- `walkthrough.md`: the project in build order, with what to check at each stage
- `mapping-table.md`: Week 2 (Express) compared with Week 3 (FastAPI)
- `decisions/`: why Docker, Postgres, migrations, auth, errors and the web app were done the way they were
- `cut-list.md`: what gets dropped first if time runs out
- `ai-log.md`: the AI use log
