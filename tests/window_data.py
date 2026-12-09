"""One small data set and the order it should come out in, written out by hand.

Used by the unit tests (fake repository) and the API tests (real SQL), so both are held to the
same answer. The expected order here is plain Python and does not use any app code.

The data is chosen to be awkward on purpose: several tasks share a due date, three have none,
titles repeat with different capitals, and the statuses repeat.
"""

from datetime import date
from types import SimpleNamespace

from app.domain import Ordering, TaskStatus

D1, D2, D3 = date(2027, 1, 10), date(2027, 1, 11), date(2027, 1, 12)
TITLES = ["banana", "Apple", "cherry", "apple", "Banana", "date", "cherry", "Fig", "apple", "egg", "grape"]
DUES = [D3, None, D1, D3, D1, None, D2, D3, None, D2, D1]
STATUSES = [TaskStatus.todo, TaskStatus.done, TaskStatus.in_progress] * 4

# Ids are 1, 2, 3... in this order, and so is the order they were created in.
ROWS = [
    SimpleNamespace(id=n + 1, title=TITLES[n], due=DUES[n], status=STATUSES[n]) for n in range(len(TITLES))
]

ORDERINGS = [Ordering(field, descending) for field in ("created_at", "due_date", "title", "status") for descending in (False, True)]
RANK = {TaskStatus.todo: 0, TaskStatus.in_progress: 1, TaskStatus.done: 2}


def expected_ids(ordering: Ordering, rows=ROWS) -> list[int]:
    """The ids in the order the list should be in. Ties go by id, the same way as the sort.
    Tasks with no due date are last, whichever way the due dates are sorted."""
    desc = ordering.descending
    if ordering.field == "due_date":
        dated = sorted((r for r in rows if r.due), key=lambda r: (r.due, r.id), reverse=desc)
        undated = sorted((r for r in rows if not r.due), key=lambda r: r.id, reverse=desc)
        return [r.id for r in dated + undated]
    keys = {
        "created_at": lambda r: r.id,
        "title": lambda r: (r.title.lower(), r.id),
        "status": lambda r: (RANK[r.status], r.id),
    }
    return [r.id for r in sorted(rows, key=keys[ordering.field], reverse=desc)]
