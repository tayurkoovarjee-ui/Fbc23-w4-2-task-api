# AI log

Tool: Claude (Anthropic), in the Claude app.


## Monday 23 November

**Used it for:** reading the Week 3 brief andfirst drafts of the README, decision records, mapping table and cut list.

**Kept:** the three layers (routes, services, repositories), Argon2 for password hashing, JWT tokens, running the migrations when the API container starts, a named volume for the data, and a database healthcheck so the API waits for Postgres.


**Problem:** I ran `docker compose up` from my Desktop and got "no configuration file provided". The command has to be run inside the project folder, next to `docker-compose.yml`.

## Tuesday 24 November

**Used it for:**Docker problems, and how they were fixed:
- "password authentication failed for user taskuser". The database volume from an earlier run still held the old password, because Postgres only sets the password the first time it creates the database. Fix: `docker compose down -v`, then start again.
- Warnings that a variable called `_` was not set. They meant `.env` contained `$_`, which Docker reads as a variable. It came from the PowerShell command for generating a secret. Fix: use the text the command prints, as plain text.

**Also used it for:** step-by-step instructions for running the stack and the Postman collection.

**Checked on my machine:** the Docker build, which Claude could not run in its own environment. It built and started for me.

## Wednesday 25 November

**Used it for:**
- Fixing sign-in for the demo users. The `users` table was empty, so the seed had never been run against my database.
- The seed script as Claude first wrote it skipped users that already existed and left their old password in place, which made changed passwords look ignored. I asked about it and the script was changed to read the password from `SEED_PASSWORD` and to say clearly when it skips someone.

## Wednesday 2 December (Week 4.2, tests)

**Used it for:** reading the Week 4.2 brief:
- A `Clock` that the services are given instead of reading the system clock, so tests can say what today is. The matching decision record is `docs/decisions/0006-the-clock-and-today.md`.
- The test suite: unit tests with a fake repository and a fake clock, and API tests against a real PostgreSQL database, covering S-1 to S-10 and my own scenarios (the plan is `docs/test-plan.md`).
- Coverage setup (`.coveragerc`, `pytest.ini`), the break-it-on-purpose table in the README, and updates to the Postman collection and the README.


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
