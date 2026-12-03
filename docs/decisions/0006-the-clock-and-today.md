# 0006 The clock, and what "today" means

**Decision.** "Today" is the current date in UTC. The services never read the system clock. They are handed a `Clock` (`app/clock.py`) with two methods, `now()` and `today()`. The real one, `SystemClock`, is created in one place, the `get_clock()` dependency in `app/dependencies.py`. Tests replace it with `FakeClock`, which says whatever date the test needs and only moves when the test moves it.

**Why UTC and not the server's local date.** The API runs in a Docker container, where the local time zone is UTC anyway, so the two would agree there. Choosing UTC means the answer is the same on a laptop in Johannesburg and on a server in another country, and it does not change when a machine's time zone setting does. Due dates are stored as plain dates with no time zone, so one fixed reference is the only way the rule can be the same for everyone.

**Why a dependency and not `date.today()` inside the service.** The rule "a due date cannot be earlier than today" is only testable if the test controls today. With `date.today()` inside the service, a test would need a date that is always in the future, which stops working one day, or would have to patch the library. With a `Clock` passed in, the test for "yesterday is refused, today is accepted" reads the same on any day it is run, and the midnight test (a task becomes overdue exactly at 00:00:00) takes one line: `clock.advance(seconds=1)`.

**What it costs.** Between 00:00 and 02:00 in South Africa (UTC+2), the UTC date is still the previous day. In that window a person who adds a task due on their own "yesterday" gets it accepted, where they might expect a refusal, because that date is the API's "today". It is the only wrong answer the choice can give, it lasts two hours a day, and it errs on the side of accepting. A later change could add a time zone setting. It is not needed for this brief.

**Where it applies.** Creating and updating tasks (NR-2), the overdue list (NR-3), the overdue count in the summary (NR-4), and the web page's "(overdue)" label, which uses the same clock so the page and the rules cannot disagree.

**What the due-date rule does on an update.** Only a due date that is being changed has to be today or later. If a request sends the date the task already has, nothing is checked, so a late task can still be renamed or finished. This matters because the web edit form sends every field back each time, including the old due date.

**Not covered here.** NR-5 (limiting sign-in attempts) was not attempted, so there is no decision about where attempts are counted.
