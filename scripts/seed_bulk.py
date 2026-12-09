"""Adds sample tasks to alice@example.com, to try out pagination.

    docker compose exec api python -m scripts.seed_bulk        (adds 100)
    docker compose exec api python -m scripts.seed_bulk 250    (adds 250)

Alice must exist already (run scripts.seed first). Running it twice adds twice.
"""

import sys
from datetime import UTC, datetime, timedelta

from app.db import get_sessionmaker
from app.domain import NewTask, TaskStatus
from app.repositories.tasks import SqlTaskRepository
from app.repositories.users import SqlUserRepository

EMAIL = "alice@example.com"


def main(count: int) -> None:
    today = datetime.now(UTC).date()  # the API's "today" is the UTC date
    statuses = list(TaskStatus)
    with get_sessionmaker()() as session:
        user = SqlUserRepository(session).get_by_email(EMAIL)
        if user is None:
            raise SystemExit(f"{EMAIL} does not exist. Run: python -m scripts.seed")
        tasks = SqlTaskRepository(session)
        for i in range(1, count + 1):
            # Every 4th task has no due date; the rest fall today or in the next 29 days.
            due = None if i % 4 == 0 else today + timedelta(days=i % 30)
            tasks.add(user.id, NewTask(f"Task {i}", f"Sample task number {i}", due, statuses[i % len(statuses)]))
    print(f"added {count} tasks to {EMAIL}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)