"""Turning a position in the task list into text a client can hand back, and back again.

The text is the last task's due date and id, as JSON, in URL-safe base64. Clients should
treat it as opaque. It is not signed: it only says where to continue from, and every
query still filters on the signed-in user's id, so a made-up cursor cannot reach another
user's tasks. It can only start the list somewhere else in the caller's own tasks.
"""

import base64
import binascii
import json
from datetime import date, datetime

from app.domain import Cursor, Ordering, Position, Task, TaskStatus
from app.errors import InvalidCursor


def encode(task: Task) -> str:
    payload = {"d": task.due_date.isoformat() if task.due_date else None, "i": task.id}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")  # no "=" padding in a URL


def decode(text: str) -> Cursor:
    """Raises InvalidCursor for anything that is not exactly what encode() makes."""
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        payload = json.loads(raw)
        task_id = payload["i"]
        due = payload["d"]
        # bool is a kind of int in Python, so rule it out by hand.
        if not isinstance(task_id, int) or isinstance(task_id, bool) or task_id < 1:
            raise ValueError("bad id")
        if due is not None and not isinstance(due, str):
            raise ValueError("bad date")
        return Cursor(due_date=date.fromisoformat(due) if due is not None else None, id=task_id)
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise InvalidCursor() from None


# ---- cursors for a list with a sort menu (the web page)
#
# Same idea, but the cursor also names the ordering it belongs to, and holds the sort value
# that ordering uses: the creation time, the due date, the title or the status.


def _value_of(ordering: Ordering, task: Task) -> str | None:
    return {
        "created_at": task.created_at.isoformat(),
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "title": task.title,
        "status": task.status.value,
    }[ordering.field]


def encode_position(ordering: Ordering, task: Task) -> str:
    payload = {"o": ordering.name, "v": _value_of(ordering, task), "i": task.id}
    return base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")


def decode_position(text: str, ordering: Ordering) -> Position:
    """Raises InvalidCursor if the text is not exactly what encode_position made for THIS ordering.
    A cursor made while sorting one way is refused when the sort is something else."""
    try:
        payload = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
        task_id, value = payload["i"], payload["v"]
        if payload["o"] != ordering.name:
            raise ValueError("cursor is for another ordering")
        if not isinstance(task_id, int) or isinstance(task_id, bool) or task_id < 1:
            raise ValueError("bad id")
        if ordering.field == "due_date":
            value = None if value is None else date.fromisoformat(value)
        elif not isinstance(value, str):
            raise ValueError("bad value")
        elif ordering.field == "created_at":
            value = datetime.fromisoformat(value)
            if value.tzinfo is None:
                raise ValueError("time without a zone")
        elif ordering.field == "status":
            value = TaskStatus(value).value
        return Position(value=value, id=task_id)
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise InvalidCursor() from None
