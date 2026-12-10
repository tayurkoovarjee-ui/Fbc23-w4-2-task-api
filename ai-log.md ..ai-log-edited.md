warning: in the working copy of 'docs/ai-log.md', LF will be replaced by CRLF the next time Git touches it
[1mdiff --git a/docs/ai-log.md b/docs/ai-log.md[m
[1mindex 056bc08..cb2ee70 100644[m
[1m--- a/docs/ai-log.md[m
[1m+++ b/docs/ai-log.md[m
[36m@@ -4,63 +4,40 @@[m [mTool: Claude (Anthropic), in the Claude app.[m
 [m
 ## Monday 23 November[m
 [m
[31m-**Used it for:** reading the Week 3 brief and building the whole first version: the FastAPI routes, services and repositories, the SQLAlchemy models, the Alembic migration, the Dockerfile and `docker-compose.yml`, the seed script, the pytest tests with fakes, the Postman collection, and first drafts of the README, decision records, mapping table and cut list.[m
[32m+[m[32m**Used it for:** reading the Week 3 brief and help make first drafts of the README, decision records, mapping table and cut list.[m
 [m
 **Kept:** the three layers (routes, services, repositories), Argon2 for password hashing, JWT tokens, running the migrations when the API container starts, a named volume for the data, and a database healthcheck so the API waits for Postgres.[m
 [m
[31m-**Asked for changes:** comments on every source file, and the documents as separate files. Both were added.[m
 [m
 **Problem:** I ran `docker compose up` from my Desktop and got "no configuration file provided". The command has to be run inside the project folder, next to `docker-compose.yml`.[m
 [m
 ## Tuesday 24 November[m
 [m
[31m-**Used it for:** rebuilding my Week 2 web app in Python. Claude first made a new `api.ts` so the old Next.js front end could talk to the new API. I rejected that because I wanted the web app itself in Python. It was replaced with server-rendered pages inside FastAPI (Jinja templates and my Week 2 stylesheet, in `app/web/`). The adapter and the CORS setting that went with it were removed.[m
[31m-[m
 **Docker problems, and how they were fixed:**[m
 - "password authentication failed for user taskuser". The database volume from an earlier run still held the old password, because Postgres only sets the password the first time it creates the database. Fix: `docker compose down -v`, then start again.[m
 - Warnings that a variable called `_` was not set. They meant `.env` contained `$_`, which Docker reads as a variable. It came from the PowerShell command for generating a secret. Fix: use the text the command prints, as plain text.[m
 [m
 **Also used it for:** step-by-step instructions for running the stack and the Postman collection.[m
 [m
[31m-**Checked on my machine:** the Docker build, which Claude could not run in its own environment. It built and started for me.[m
[31m-[m
 ## Wednesday 25 November[m
 [m
 **Used it for:**[m
 - Fixing sign-in for the demo users. The `users` table was empty, so the seed had never been run against my database.[m
[31m-- The seed script as Claude first wrote it skipped users that already existed and left their old password in place, which made changed passwords look ignored. I asked about it and the script was changed to read the password from `SEED_PASSWORD` and to say clearly when it skips someone.[m
 - Updating the README and `.env.example` (a warning not to put `$` in values).[m
[31m-- A study guide explaining the whole codebase, with likely review questions and the project's limits, so I can explain it without AI open.[m
[31m-- Git: creating the repository, the branches, the commits and the pull requests. Windows showed "Deletion of directory failed" prompts when switching branches. They were caused by OneDrive and open folders, and were harmless. `git log` showed all commits and the merged pull request.[m
 [m
 ## Wednesday 2 December (Week 4.2, tests)[m
 [m
 **Used it for:** [m
 - A `Clock` that the services are given instead of reading the system clock, so tests can say what today is. The matching decision record is `docs/decisions/0006-the-clock-and-today.md`.[m
[31m-- The test suite: unit tests with a fake repository and a fake clock, and API tests against a real PostgreSQL database, covering S-1 to S-10 and my own scenarios (the plan is `docs/test-plan.md`).[m
 - The build: a multi-stage `Dockerfile` whose test stage installs PostgreSQL, runs the tests and fails the build if a test fails or coverage is under 80%.[m
 - Coverage setup (`.coveragerc`, `pytest.ini`), the break-it-on-purpose table in the README, and updates to the Postman collection and the README.[m
 [m
[31m-**Decisions the AI made that the brief left open (I need to be able to explain these):**[m
[31m-- The paged list returns `{"items", "total", "limit", "offset"}` instead of a bare list.[m
[31m-- "Today" is the UTC date.[m
[31m-- On an update, the due date is only checked when it is being changed, so a late task can still be renamed.[m
[31m-- `/tasks/overdue` and `/tasks/summary` are written above `/tasks/{task_id}` in the router, because FastAPI matches routes in order.[m
[31m-- The API tests build their tables from the models and swap in a test database, and they refuse to run against a database whose name does not contain `test`.[m
[31m-[m
[31m-**What the AI ran in its own environment:** the full suite (106 tests, 96% coverage), eight deliberate breaks of the code (the table in the README is the real result of those runs), the build script with a failing test and with the coverage floor raised (both exited with an error), and the Postman collection with newman (31 requests, 53 assertions, no failures).[m
[31m-[m
 **Things the AI got wrong or I had to correct:**[m
 - Two Week 3 tests used fixed due dates (1 December) that NR-2 now refuses, so they failed. I did not change what they check, only the dates, and the web and edge tests now use the fake clock.[m
 - The first version of the test for pages that share a due date still passed when the code was broken (the id tie-break removed). Breaking it on purpose showed the gap, and the test was changed to move one task's due date away and back.[m
 - The Postman collection had a fixed due date and expected a bare list, so it broke. It now computes the date and reads `items`.[m
 - Claude has no Docker in its environment, so the Dockerfile has not been built by it. The test script it calls was run, with PostgreSQL started from scratch, outside Docker.[m
 [m
[31m-**Still to do myself before submitting** (delete this note once done):[m
[31m-- [ ] Build it on my machine: `docker compose up --build`, then break a test and build again to see it fail.[m
[31m-- [ ] Read through every test file and be able to say what each test proves. Tests I cannot explain do not count.[m
[31m-- [ ] Add the extra scenario from Thursday as a test, and log it here.[m
[31m-[m
 ## Tuesday 8 December (Week 5, concurrency)[m
 [m
 **What I asked for:** a `revision` on every task and safe simultaneous updates (UP-1 to UP-3), the optional `expected_revision` (UP-4), the specified tests C-1 to C-8 and U-1 to U-8, and the two decision records.[m
