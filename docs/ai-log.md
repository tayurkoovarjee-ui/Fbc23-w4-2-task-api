# AI log

Tool: Claude (Anthropic), in the Claude app.

Most of this project was written by Claude, not by me. I gave it the brief and it produced the code, the tests and the documents. I ran everything on my own machine, hit the problems below, and used Claude to understand and fix them. To be able to explain the code, I have the comments in every source file and a written study guide in `docs/code-explanation.md`.

## Monday 23 November

**Used it for:** reading the Week 3 brief and building the whole first version: the FastAPI routes, services and repositories, the SQLAlchemy models, the Alembic migration, the Dockerfile and `docker-compose.yml`, the seed script, the pytest tests with fakes, the Postman collection, and first drafts of the README, decision records, mapping table and cut list.

**Kept:** the three layers (routes, services, repositories), Argon2 for password hashing, JWT tokens, running the migrations when the API container starts, a named volume for the data, and a database healthcheck so the API waits for Postgres.

**Asked for changes:** comments on every source file, and the documents as separate files. Both were added.

**Problem:** I ran `docker compose up` from my Desktop and got "no configuration file provided". The command has to be run inside the project folder, next to `docker-compose.yml`.

## Tuesday 24 November

**Used it for:** rebuilding my Week 2 web app in Python. Claude first made a new `api.ts` so the old Next.js front end could talk to the new API. I rejected that because I wanted the web app itself in Python. It was replaced with server-rendered pages inside FastAPI (Jinja templates and my Week 2 stylesheet, in `app/web/`). The adapter and the CORS setting that went with it were removed.

**Docker problems, and how they were fixed:**
- "password authentication failed for user taskuser". The database volume from an earlier run still held the old password, because Postgres only sets the password the first time it creates the database. Fix: `docker compose down -v`, then start again.
- Warnings that a variable called `_` was not set. They meant `.env` contained `$_`, which Docker reads as a variable. It came from the PowerShell command for generating a secret. Fix: use the text the command prints, as plain text.

**Also used it for:** step-by-step instructions for running the stack and the Postman collection.

**Checked on my machine:** the Docker build, which Claude could not run in its own environment. It built and started for me.

## Wednesday 25 November

**Used it for:**
- Fixing sign-in for the demo users. The `users` table was empty, so the seed had never been run against my database.
- The seed script as Claude first wrote it skipped users that already existed and left their old password in place, which made changed passwords look ignored. I asked about it and the script was changed to read the password from `SEED_PASSWORD` and to say clearly when it skips someone.
- Updating the README and `.env.example` (a warning not to put `$` in values).
- A study guide explaining the whole codebase, with likely review questions and the project's limits, so I can explain it without AI open.
- Git: creating the repository, the branches, the commits and the pull requests. Windows showed "Deletion of directory failed" prompts when switching branches. They were caused by OneDrive and open folders, and were harmless. `git log` showed all commits and the merged pull request.

## Wednesday 2 December (Week 4.2, tests)

**Used it for:** 
- A `Clock` that the services are given instead of reading the system clock, so tests can say what today is. The matching decision record is `docs/decisions/0006-the-clock-and-today.md`.
- The test suite: unit tests with a fake repository and a fake clock, and API tests against a real PostgreSQL database, covering S-1 to S-10 and my own scenarios (the plan is `docs/test-plan.md`).
- The build: a multi-stage `Dockerfile` whose test stage installs PostgreSQL, runs the tests and fails the build if a test fails or coverage is under 80%.
- Coverage setup (`.coveragerc`, `pytest.ini`), the break-it-on-purpose table in the README, and updates to the Postman collection and the README.

**Decisions the AI made that the brief left open (I need to be able to explain these):**
- The paged list returns `{"items", "total", "limit", "offset"}` instead of a bare list.
- "Today" is the UTC date.
- On an update, the due date is only checked when it is being changed, so a late task can still be renamed.
- `/tasks/overdue` and `/tasks/summary` are written above `/tasks/{task_id}` in the router, because FastAPI matches routes in order.
- The API tests build their tables from the models and swap in a test database, and they refuse to run against a database whose name does not contain `test`.

**What the AI ran in its own environment:** the full suite (106 tests, 96% coverage), eight deliberate breaks of the code (the table in the README is the real result of those runs), the build script with a failing test and with the coverage floor raised (both exited with an error), and the Postman collection with newman (31 requests, 53 assertions, no failures).

**Things the AI got wrong or I had to correct:**
- Two Week 3 tests used fixed due dates (1 December) that NR-2 now refuses, so they failed. I did not change what they check, only the dates, and the web and edge tests now use the fake clock.
- The first version of the test for pages that share a due date still passed when the code was broken (the id tie-break removed). Breaking it on purpose showed the gap, and the test was changed to move one task's due date away and back.
- The Postman collection had a fixed due date and expected a bare list, so it broke. It now computes the date and reads `items`.
- Claude has no Docker in its environment, so the Dockerfile has not been built by it. The test script it calls was run, with PostgreSQL started from scratch, outside Docker.

**Still to do myself before submitting** (delete this note once done):
- [ ] Build it on my machine: `docker compose up --build`, then break a test and build again to see it fail.
- [ ] Read through every test file and be able to say what each test proves. Tests I cannot explain do not count.
- [ ] Add the extra scenario from Thursday as a test, and log it here.

## Tuesday 8 December (Week 5, concurrency)

**What I asked for:** a `revision` on every task and safe simultaneous updates (UP-1 to UP-3), the optional `expected_revision` (UP-4), the specified tests C-1 to C-8 and U-1 to U-8, and the two decision records.

**What the AI produced:**
- The migration `0004` (the `revision` column and the `idempotency_keys` table), the repository methods `add_once` and `update`, the service and router changes, and `tests/api/concurrency.py` (threads that wait at a barrier and are let go together).
- Tests on the real database for every scenario, plus the same-moment versions, a unit file and an edge file.

**Things the AI got wrong or I had to correct:**
- Four of the first concurrency tests (C-9, U-6, U-8 and the reopen test) failed on the unprotected code only 12 or 19 times out of 20. One pair of requests can get lucky. They were changed to race many keys or tasks at once, and then failed 20 out of 20.
- The unprotected version first failed the 24-hour test as well, because it had left out the expiry. That is a missing feature and not a race, so the expiry was added to it, and only the real race tests fail now.
- A sentence in the README gave a revision number for the unprotected code that had not been measured. It was measured (5 to 7, where 26 is right) and the sentence was corrected.


## What I changed or rejected, in short

- Rejected the Next.js adapter. Chose pages served by FastAPI instead.
- Changed the seed script so the demo password can be set.
- Changed my `.env` values after the Docker errors.
- Asked for comments on all the code and for separate documents.
- Week 4.2: changed the dates in two old tests, and changed the ordering test after breaking the code showed it was too weak.

## Things the AI got wrong or left unclear

- My first instructions for generating a secret did not say clearly to paste the result, not the command. That caused the `$_` warnings.
- The first seed script's "skip existing users" behaviour was not explained, so changing a password in the file seemed to do nothing.
- The Docker setup was written without being run. Problems like the stale volume only showed up when I ran it.
