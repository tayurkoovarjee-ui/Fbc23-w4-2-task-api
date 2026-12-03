# Code explanation: how it all works

This is for answering questions without anything open. Reading it once is not enough. For each section, close the file and say it out loud in your own words. If you get stuck, open the file named in the heading and read the comments in it.

---

## 1. The whole thing in one minute

It is a task tracker with user accounts. A user registers, signs in and gets a token. With that token they create, list, read, update and delete their own tasks. Nobody can see anybody else's tasks.

It is built in Python with FastAPI. The data is in PostgreSQL. Both run in Docker containers, started together by Docker Compose. The tables are created by Alembic migrations that run every time the API container starts.

The code is split in layers, and each layer only talks to the one below it:

```
Route  ->  Service  ->  Repository  ->  PostgreSQL
(HTTP)     (rules)      (SQL only)
```

- The route deals with HTTP: it reads the request and returns a response.
- The service holds the business rules, like "a done task cannot go back to todo".
- The repository is the only place with SQL.

Everything a class needs is handed to it from outside (dependency injection), so the tests can hand in fakes instead of a real database.

---

## 2. Follow one request: POST /tasks

This is the most likely "walk me through it" question. Learn this one.

A client sends `POST /tasks` with a token and `{"title": "Buy milk"}`.

1. **Uvicorn** receives the request. It is the web server that runs the app.
2. **The logging middleware** (`app/middleware.py`) notes the start time and passes the request on.
3. **FastAPI matches the route** `POST /tasks` in `app/routers/tasks.py`.
4. **Before the route function runs, FastAPI works out its parameters:**
   - `user_id: CurrentUserId` runs `get_current_user_id`. It reads the `Authorization: Bearer` header and checks the token. A missing or bad token raises an error and the route never runs (401).
   - `body: TaskCreate` is the JSON body, parsed and validated by Pydantic. A blank title or a bad date fails here (400). This is "validation at the edge".
   - `service: TaskServiceDep` builds a `TaskService`, which needs a repository, which needs a database session. FastAPI builds each one in turn.
5. **The route function runs.** It calls `service.create(user_id, NewTask(...))`.
6. **The service** passes it to the repository. (There is no extra rule for creating.)
7. **The repository** (`app/repositories/tasks.py`) inserts a row using SQLAlchemy, commits, reloads the row to pick up the id and timestamps, and returns a `Task`.
8. **Back in the route:** it sets the `Location: /tasks/{id}` header and returns the task. `response_model=TaskOut` filters what is sent back. Status 201.
9. **The middleware** logs `POST /tasks 201 12.3ms`.
10. **The session is closed** once the request is finished.

If anything raises an error on the way, the handlers in `app/error_handlers.py` turn it into a clean JSON response.

---

## 3. File by file

### Entry point and setup

**`app/main.py`**
`create_app()` builds the app in a fixed order: read settings, set up logging, create `FastAPI()`, add the middleware, add the error handlers, include the routers, add the web pages. The last line, `app = create_app()`, creates the object. Uvicorn is started with `app.main:app`, which means "in the file `app/main.py`, use the object called `app`". That is the entry point.

It is a function so the tests can build a fresh app each time.

**`app/config.py`**
A `Settings` class (pydantic-settings) that reads environment variables: `DATABASE_URL`, `JWT_SECRET`, token lifetime, log level. It checks types and rules, for example the secret must be at least 32 characters. If a required one is missing the app refuses to start and names it. That is better than a crash on the first request. `get_settings()` is cached so the environment is read once.

*Why environment variables?* Twelve-factor config: anything that differs between machines, or is secret, stays out of the code. `.env.example` is committed, `.env` is not.

**`app/db.py`**
- `get_engine()`: the engine holds the pool of database connections. `pool_pre_ping` tests a connection before using it. `connect_timeout` stops the health check hanging when the database is down.
- `get_sessionmaker()`: a factory for sessions.
- `get_session()`: gives one session per request and closes it afterwards. It uses `yield`: the code before `yield` runs before the route, the code after runs when the request is finished, even after an error.

### The data

**`app/models.py`**
Describes the two tables as Python classes: `UserRow` and `TaskRow`. The rules are in the database too, not only in Python:
- unique email
- a foreign key from tasks to users, with `ON DELETE CASCADE`
- a check that status is one of the three values
- a check that the title is not blank
- two indexes, for listing by due date and filtering by status

The `NAMING_CONVENTION` gives every constraint a predictable name so the models and the migration always agree.

**`app/domain.py`**
Plain data types: `TaskStatus` (an enum with `todo`, `in_progress`, `done`), and the frozen dataclasses `User`, `Task` and `NewTask`. They know nothing about FastAPI or SQLAlchemy, which is what lets services be tested with fakes. "Frozen" means they cannot be changed after creation.

*Why have both `TaskRow` and `Task`?* `TaskRow` is the database's view. `Task` is what the rest of the app uses. The repository converts one to the other, so nothing above it depends on SQLAlchemy.

**`app/schemas.py`**
Pydantic models for what comes in and goes out of the API:
- `Credentials` (register): email checked, password 8 to 128 characters.
- `LoginRequest`: no minimum length, so a wrong password is a 401 and not a 400.
- `TaskCreate`: title trimmed and 1 to 100 characters, optional description and due date, status defaulting to `todo`.
- `TaskUpdate`: every field optional. A validator rejects `title: null` and `status: null`.
- `UserOut`, `TaskOut`, `TokenOut`: what is returned. `UserOut` has no password field, so the hash cannot leak by accident.

### Business rules

**`app/errors.py`**
Our own errors: `NotAuthenticated`, `InvalidCredentials`, `EmailAlreadyRegistered`, `TaskNotFound`, `InvalidStatusTransition`. Each carries its status code and message. They do not import FastAPI, so the rules stay independent of the web framework.

**`app/services/task_service.py`**
Create, list, get, update, delete. Two things to remember:
- `get` raises `TaskNotFound` when the repository returns nothing. That covers "does not exist" and "belongs to someone else". The same answer for both, on purpose.
- `update` contains **FR-8**: if the current status is `done` and the change sets it to `todo`, it raises `InvalidStatusTransition` (409). Moving from done to in_progress is allowed.

*Why is the rule in the service?* It is a business rule, so it should be the same no matter which route or database is used. Not in the route (HTTP only), not in the database (it needs the old value).

**`app/services/auth_service.py`**
- `register`: lowercases the email, checks it is not taken (409), hashes the password and stores the hash.
- `login`: finds the user, checks the password, returns a token. A wrong email and a wrong password raise the same error (FR-2). When the email is unknown it still verifies against a decoy hash, so both cases take about the same time.
- `get_user`: used by the web pages to show who is signed in.

The service depends on small interfaces (`PasswordHasher`, `TokenService`), not on Argon2 or JWT directly.

**`app/security.py`**
The real implementations:
- **Argon2PasswordHasher**: Argon2id through `argon2-cffi`. The salt and settings are inside the hash string, so only one string is stored. `verify` returns False for a wrong password instead of raising.
- **JwtTokenService**: `create` signs a token with `sub` (user id), `iat` and `exp`. `read` checks the signature, the expiry and that `exp` and `sub` exist, and only accepts the algorithm we expect. Any failure becomes `NotAuthenticated`.

### Data access

**`app/repositories/interfaces.py`**
Protocols: lists of methods a repository must have. A class counts if it has those methods; it does not have to inherit from anything. The SQL classes and the test fakes both fit.

**`app/repositories/tasks.py`**
The only task SQL. **Every query filters on `user_id`.** `_find` matches on both task id and owner, so someone else's task simply comes back as `None`. Listing orders by due date ascending with nulls last, then by id so the order is stable. `update` only sets the fields in the `changes` dictionary, which is what makes it a partial update. `delete` returns whether a row was removed.

**`app/repositories/users.py`**
`add` inserts the user. If two sign-ups with the same email happen at the same moment, the unique constraint makes one fail with `IntegrityError`, which is turned into `EmailAlreadyRegistered`. `get_by_email` and `get_by_id` look users up. Values go to the database as parameters, never pasted into SQL, which prevents SQL injection.

**`app/repositories/health.py`**
Runs `SELECT 1`. It is in this folder because it is SQL, and the rule is no SQL outside the data layer.

### The web layer

**`app/dependencies.py`**
The wiring. Each function builds one thing:

```
get_task_service -> get_task_repository -> get_session
get_auth_service -> get_user_repository, get_password_hasher, get_token_service
get_current_user_id -> bearer_scheme (reads the header), get_token_service
```

`CurrentUserId`, `TaskServiceDep` and so on are shortcuts, so a route can write `user_id: CurrentUserId`. `HTTPBearer(auto_error=False)` gives `None` when the header is missing, so we return our own 401 in our own format.

**`app/routers/`**
Thin on purpose.
- `auth.py`: `POST /auth/register` (201) and `POST /auth/login`.
- `tasks.py`: create (201 plus the Location header), list with an optional `?status=`, get, `PATCH` (partial update), delete (204). Every route has `user_id: CurrentUserId`, which is what makes it need a token.
- `health.py`: `GET /health`, 200 or 503.

In the update route, `body.model_dump(exclude_unset=True)` keeps only the fields the client actually sent. That is how a partial update works.

**`app/error_handlers.py`**
Three handlers:
- `AppError` becomes `{"message": ...}` with the error's status.
- `RequestValidationError` becomes 400 (FastAPI would use 422, but the brief says 400) with a list of `{field, message}`.
- Any other exception is logged with its traceback, and the client gets a fixed `{"message": "Internal server error"}`. No internal detail leaks.

**`app/middleware.py`**
Logs method, path, status and duration. It uses `try/finally`, so a crashed request is still logged (as 500).

### Migrations and scripts

**`migrations/env.py`**
Alembic's setup. It reads `DATABASE_URL` from the environment (the same variable as the app) and gives Alembic the models, so `alembic check` can compare them with the real database.

**`migrations/versions/0001_...py`**
The first migration. `upgrade()` creates both tables, constraints and indexes. `downgrade()` undoes it in reverse order (tasks first, because it depends on users). Alembic records the current version in a table called `alembic_version`.

**`scripts/start.sh`**
Runs inside the API container:
1. `set -e`: stop at the first error. If the migration fails, the container exits instead of serving requests with a wrong schema.
2. `alembic upgrade head`: bring the schema up to date.
3. `exec uvicorn ... --host 0.0.0.0 --port 8000`: `exec` replaces the shell with uvicorn so it receives Docker's stop signal. `0.0.0.0` means listen on all interfaces; inside a container `127.0.0.1` would not be reachable from outside.

**`scripts/seed.py`**
Creates two users and a few tasks, using the same repositories and hasher as the API. It skips users that exist, so it is safe to run twice. The password comes from `SEED_PASSWORD` or defaults to `password123`.

---

## 4. Docker, line by line

**`Dockerfile`**
- `FROM python:3.13-slim`: a small official Python image.
- `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`: no `.pyc` files, and logs appear immediately.
- `WORKDIR /srv`: the folder inside the container.
- `COPY requirements.txt .` and then `RUN pip install ...`: done *before* copying the code, so Docker caches this layer. Changing app code does not reinstall everything.
- `COPY alembic.ini / migrations / app / scripts`: only what the running app needs. Tests and docs are left out (`.dockerignore`).
- `RUN useradd ... ; USER appuser`: the app does not run as root.
- `CMD ["./scripts/start.sh"]`: migrate, then serve.

**`docker-compose.yml`**
- Service **`db`**: the official `postgres:16` image. The `POSTGRES_*` variables come from `.env` and are used to create the user and database the first time. A **named volume** `pgdata` is mounted at `/var/lib/postgresql/data`, so the data outlives the container. A **healthcheck** runs `pg_isready` every 3 seconds. `$$` stops Compose from replacing the variable itself.
- Service **`api`**: built from the Dockerfile. `ports: "8000:8000"` maps your machine's port to the container's. `DATABASE_URL` uses the host name `db`, which is the service name; Compose gives containers a network where service names work as host names. `depends_on` with `condition: service_healthy` makes the API wait until the database passes its healthcheck.
- `volumes: pgdata:` declares the volume.

*Why `service_healthy` and not plain `depends_on`?* Plain `depends_on` only waits for the container to start. Postgres takes a few more seconds before it accepts connections.

*What survives what?*
- `docker compose down`: containers go, data stays.
- `docker compose down -v`: the volume goes too, so all data is deleted.

*Why did changing the password break things?* Postgres only sets the password the first time it creates the database. After that it ignores `POSTGRES_PASSWORD`. So after changing it you must `down -v`.

---

## 5. Tests

- **`tests/fakes.py`**: `FakeUserRepository` and `FakeTaskRepository` use dictionaries in place of tables. `FakeHasher` and `FakeTokens` are fast and not secure. They fit the same Protocols as the real classes, so the services cannot tell the difference.
- **`test_task_service.py`** and **`test_auth_service.py`**: the service layer, using the fakes. They check: default status, ownership, filtering, ordering with undated tasks last, partial update, the done to todo rule, delete, hashing, duplicate email, the same error for a wrong email and wrong password.
- **`test_api_edge.py`**: builds the real app and swaps the dependencies with `app.dependency_overrides`. Checks the 400 field error, 401 without a token, the Location header, the 409. No database.
- **`test_web.py`**: the web pages with the same trick.
- **Postman collection**: runs against the real running system, database included, so it covers the SQL layer. Every endpoint has a success test and most have a failure test.

*What is not covered by pytest?* The SQL repositories. They are covered by the Postman run and by hand against Postgres. Say so if asked.

---

## 6. The web app (`app/web/`)

Extra to the brief, and first on the cut list. It is the Week 2 app as server-rendered pages under `/app`.

- The routes read form fields, validate them with the **same schemas** as the API, call the **same services**, and render a Jinja template. No SQL, no rules duplicated.
- **Sessions:** a plain form post cannot send an `Authorization` header, so the API's token is stored in a cookie. The cookie is `HttpOnly` (page scripts cannot read it) and `SameSite=Lax` (the browser does not send it on cross-site form posts, which is the protection against CSRF). It is not marked `Secure` because the project runs on plain `http://localhost`; behind HTTPS it should be.
- **Post-redirect-get:** after every form post the server answers with a 303 redirect to a normal GET page, so refreshing does not submit the form again.
- **Notices** like "Task added." come from a code in the address (`?msg=added`) that maps to a fixed text, so nobody can put their own words on the page.
- **Escaping:** Jinja escapes values by default. A title like `<script>` shows as text. There is a test for it.
- **Search and sort** run in `views.py`, because the API only filters by status.
- `LoginRequired` is an exception raised by the cookie check. A handler turns it into a redirect to the sign-in page.

---

## 7. Mapping to Week 2 (Express)

| Concept | Express | FastAPI (this project) |
|---|---|---|
| Entry point | `server.ts` | `app/main.py`, run by uvicorn as `app.main:app` |
| Startup | config, app, middleware, routes, listen | `create_app()` does the same in the same order; uvicorn listens |
| Middleware | `app.use(...)` | `@app.middleware("http")` in `middleware.py` |
| Routing | `router.post(...)` | `@router.post(...)` on an `APIRouter` |
| Validation | Zod | Pydantic models as parameter types |
| Dependency injection | constructor arguments | `Depends(...)` plus `dependencies.py` |
| Configuration | `.env` | pydantic-settings reading environment variables |
| Error handling | error middleware with `next(err)` | `@app.exception_handler(...)` |
| Data access | repository layer | repository classes with SQLAlchemy |

---

## 8. How `Depends` works (be able to say this cold)

When a request arrives, FastAPI looks at the route function's parameters. For each one marked with `Depends(f)`, it calls `f` first, and if `f` has its own `Depends` parameters, it calls those first. It passes the results in. A dependency with `yield` (like `get_session`) runs its cleanup when the request is finished. If the same dependency is needed twice in one request, it is built once.

It is the same idea as passing things into a constructor at startup, but per request, and wired by declaring parameters instead of writing the construction by hand. Tests use `app.dependency_overrides` to replace any of these functions with a fake.

*What would break if you removed it?* The routes would have to create their own database sessions, services and hashers. The code would be tied to the real database and impossible to test with fakes.

---

## 9. Questions you are likely to get

**Walk me through what happens on POST /tasks.** Section 2.

**Why three layers?** The brief requires it, and it makes the rules testable without a database. Each layer has one job.

**Why 404 and not 403 for another user's task?** A 403 would confirm the task exists. A 404 reveals nothing.

**How do you make sure a user only sees their own tasks?** The user id comes from the verified token, never from the request body. Every repository query filters on it.

**Why 400 and not FastAPI's default 422?** The brief specifies 400. I replaced the validation handler and made it list each bad field.

**Why Argon2?** It is deliberately slow and memory-hungry, which makes guessing passwords expensive. The OWASP cheat sheet lists Argon2id first. The salt is generated automatically and stored inside the hash.

**How does the token work?** A JWT has three parts: header, payload and signature. The payload holds the user id and an expiry. It is signed with `JWT_SECRET`, so nobody can change it without the secret. It is not encrypted, so nothing secret goes in it. The server stores nothing: it only checks the signature and the expiry.

**What happens if `JWT_SECRET` is missing?** The settings validation fails at startup and the app refuses to start, naming the missing value.

**What if the database starts slowly?** The healthcheck and `service_healthy` make the API wait. If the migration still fails, `start.sh` stops and the container exits.

**Why do migrations run at startup?** The brief wants the schema built from scratch with no manual steps. `docker compose up` is enough.

**What does the named volume do?** It keeps the data when the container is removed. Only `down -v` deletes it.

**Why does the Dockerfile copy `requirements.txt` first?** Layer caching. The slow install layer is reused until the requirements change.

**Why not run as root in the container?** If the app were compromised, the attacker would have fewer rights.

**What is a Protocol, and why use one instead of a base class?** It describes the methods something must have. Anything that matches counts, with no inheritance. The fakes match the real repositories without importing them.

**How do you prevent SQL injection?** SQLAlchemy sends values as parameters. They are never joined into the SQL text.

**Two people register the same email at the same time?** The service checks first, but two checks can both pass. The unique constraint is the final guard: the second insert fails and the repository turns it into a 409.

**Why the decoy hash on login?** So a request for an unknown email takes about as long as one with a wrong password. Otherwise response time would reveal which emails are registered.

**What does `exclude_unset=True` do?** It keeps only the fields the client actually sent, so a PATCH does not overwrite the rest with defaults.

**Why does a failed request not leak details?** The catch-all handler logs the traceback and returns a fixed message.

**How do the tests run without a database?** The services get fakes in place of the repositories, and the API-level tests swap the wiring with `dependency_overrides`.

**What is not tested automatically?** The real SQL. It is covered by the Postman run against the running system.

**Why a cookie in the web app?** A plain HTML form cannot send an Authorization header. The cookie holds the same token, marked HttpOnly and SameSite=Lax.

---

## 10. Limits you should admit to

Being honest about these is better than being caught by them.

- No refresh tokens, no logout on the API side, and a token cannot be revoked before it expires.
- No rate limiting on login.
- No pagination on the task list.
- Each repository method commits on its own, so an operation that needs several steps to succeed or fail together would need a unit-of-work pattern.
- The JWT uses one shared secret (HS256). A larger system would use asymmetric keys.
- The session cookie is not marked `Secure`, because it runs on http.
- The web app's search and sort happen in memory after the list is loaded.
- The SQL repositories have no automated test of their own.

---

## 11. If you are asked something you do not know

Say what you do know, say where in the code you would look, and say how you would find out. For example: "I did not cover that. I would check `app/dependencies.py` to see how it is wired." That is a better answer than guessing.

Do not read from this file during the review. Walk through the code in the editor instead: open `app/main.py`, then follow one request through the files, as in section 2.
