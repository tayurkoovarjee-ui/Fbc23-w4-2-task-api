# 0007 Idempotent create: keys, content and how long they live

**Decision.** `POST /tasks` needs an `Idempotency-Key` header holding a UUID. The first time a user sends a key, the task is made and the key is saved with a copy of the answer. If the same user sends the same key again, no task is made and they get the saved answer back, with the same status code and body.

**What a key is scoped to.** One user. The table `idempotency_keys` has the primary key `(user_id, key)`, so two users can send the same UUID and each gets their own task, and a key can never be used to see someone else's result. It is not scoped to a URL, because only one endpoint uses keys.

**What I store.** The user id, the key, a fingerprint of the content (a SHA-256 hash), the status code (always 201, because only successes are saved) and the response as JSON. I store a copy of the response and not just the task id, because the brief says a repeat gets the original answer even if the task has changed since (IK-2, test C-2). If I only stored the id and read the task again, the repeat would show the new title and the new revision.

**What counts as the same content.** The four things a create request can set: `title`, `description`, `due_date` and `status`, after validation. That means `"  Pay rent "` and `"Pay rent"` are the same, because the title is trimmed first, and leaving `status` out is the same as sending `"todo"`. A different value in any of the four fields with a used key is a 422. I did not count the order of the JSON fields or any other header. Those do not change what task you are asking for.

**What happens when two requests with one key arrive together.** The first thing the code does is `INSERT ... ON CONFLICT DO NOTHING` on the key. The primary key lets only one row exist, so if another request is in the middle of claiming the same key, this statement waits for it. When the other one commits, my insert does nothing and I read what it saved. If the other one rolled back, my insert goes through and I make the task. The task, the key and the saved response are all written in one transaction, so a failure part-way leaves nothing behind (IK-5).

**Other ways I considered.**
- *Look the key up, then insert it if it is not there.* This is the obvious first version, and it is the one I broke on purpose for the tests. Two requests can both look, both see nothing, and both make a task. A unique constraint stops two key rows, but by then the second task already exists.
- *A lock in the application (a Python `Lock`).* It would only work inside one process. The API can run as more than one process or container, and then each has its own lock.
- *PostgreSQL advisory locks.* They would work, but they are one more thing to explain, and the primary key does the same job and also gives me the stored row.
- *Redis or a cache for the keys.* It would add a second system, and the key and the task could then disagree after a crash, because they would not be saved in one transaction.

**How long a key is remembered: 24 hours.** I picked the length Stripe uses. A client retries a dropped request within seconds or minutes, so a day is more than enough, and it keeps the table from growing forever. There is no clean-up job (the brief says I do not need one). Instead, when a key arrives that is older than 24 hours, the code deletes that one row first, inside the same transaction, and treats the key as new. Old rows for keys that never come back stay in the table until someone clears them. That is a known cost, and a scheduled `DELETE` would fix it.

**What a repeat does not check.** Whether the due date is in the past. A request that worked yesterday with a due date of today would be refused today if the rule ran again, and then the retry would not get its answer back. The due-date rule only runs when a task is really being made.

**What it costs.** Every create does one extra insert and one extra update. A key row is about 300 bytes. A client that reuses a key by mistake for a different task gets a 422, which is the point, but it means the client must make a new UUID for each new task.

**Not covered.** The web form (`/app/tasks`) does not send a key, so a double click there can still make two tasks. The brief is about the API, so I left it.
