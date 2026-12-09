# 0008 Safe updates: the revision, the lock, and what "winning" means

**Decision.** Every task has an integer `revision`. It is 1 when the task is created and goes up by exactly 1 on every successful update, however many fields the update changed. An update is done in one database transaction that first locks the task row (`SELECT ... FOR UPDATE`), then checks the rules against the task as it is, then writes the changes and the new revision, then reads the result back, and only then commits.

**The problem it solves.** Two requests each read the task, work out the new values and write them back. If both read revision 4, both write revision 5, and one update has been lost without anyone being told. With the lock, the second request waits until the first has committed, and then reads the task again, so it sees revision 5 and writes 6.

**Why the rules run inside the lock.** The rule "a finished task cannot go back to todo" needs the current status. If the code read the task first and updated it afterwards, a request that finishes the task could arrive in between, and the reopen would still go through because it had checked the old status. Moving the check inside the locked step (the service hands the repository a `check` function) makes the rule true at the moment the write happens.

**Why the response is read before the commit.** After the commit, another update can go in straight away. If I read the row back after committing, my response could show someone else's revision and title. Reading it while I still hold the lock means the response is the task exactly as my update left it (UP-3, last bullet).

**Other ways I considered.**
- *Optimistic locking only:* `UPDATE ... WHERE id = :id AND revision = :n` and retry on failure. It works, but it needs a retry loop, and it can make a client with no `expected_revision` fail when it did nothing wrong. Here an update with no `expected_revision` should always succeed.
- *Just `SET revision = revision + 1` in a single SQL statement, with no lock.* This fixes the counting. It does not fix the business rules, because those are checked in Python before the statement, so the done-to-todo rule could still be beaten by a request arriving at the same moment.
- *`SERIALIZABLE` transactions.* PostgreSQL would then abort one of two conflicting transactions, and the code would have to catch that and retry. It is more machinery for the same result.
- *A lock in Python.* Only works inside one process.

**What "winning" means when two requests change the same field.** The one that gets the higher revision wins. The lock puts the requests in a line, and each one gets the next number when it writes, so the request that is last in the line has the highest revision and its value is the final one. This is last-write-wins, and the revision shows who was last. I did not try to merge values.

**Changes to different fields are both kept.** The update only writes the fields that were sent. A request that sets the title does not write the status, so it cannot undo another request's status change.

**What can be updated (UP-1).** `title`, `description`, `status`, and the `due_date` that the endpoint already accepted. A request that sends none of these is a 400, including one that only has `expected_revision`, because that says what to check and not what to change.

**How a description is cleared.** By sending `"description": null`. Leaving the field out means "do not change it". An empty string `""` is a real description that happens to be empty, and it is saved as it is. I chose null because the code already told the two cases apart (it only writes the fields that were sent), and JSON has a value for "nothing".

**An update that changes nothing.** Sending the values a task already has is still a successful update, so the revision goes up by 1. The brief says "every successful update", and having a special case would make the count harder to check from outside.

**UP-4, `expected_revision`.** If it is sent and the task's current revision is different, the answer is 409 and nothing changes. The comparison happens inside the lock, so two requests with the same `expected_revision` cannot both pass: the first one writes revision 2, and the second one then sees revision 2 and gets the 409. Exactly one succeeds. It fits with UP-3 like this: requests without `expected_revision` always succeed and are put in a line, and requests with it are a compare-and-set. If they arrive together, each guarded request is checked against whatever the revision is when its turn comes. If the revision does not match, it gets 409. The ownership check is first (another user's task is a 404, whatever revision they send), then the revision check, then the status rule, so a client with stale data is told about that before anything else.

**Existing tasks.** The migration adds the column with a default of 1, so tasks made before Week 5 start at revision 1.

**What it costs.** Updates to one task are done one at a time. Updates to different tasks are not affected, because the lock is on one row. The lock is held only for a few statements.
