from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response

from app.dependencies import CurrentUserId, TaskServiceDep
from app.domain import NewTask, TaskStatus
from app.errors import InvalidIdempotencyKey
from app.schemas import TaskCreate, TaskCursorPageOut, TaskOut, TaskPageOut, TaskSummaryOut, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])

# Every route below takes "user_id: CurrentUserId". That is what makes them
# require a token (401 without one) and tells the service whose tasks to use.


def idempotency_key(idempotency_key: Annotated[str | None, Header()] = None) -> UUID:
    """IK-1: the Idempotency-Key header must be there and must be a UUID.

    It is read here rather than declared as a required header so that the answer is the same
    400 with a clear message as every other error, not a validation list."""
    if idempotency_key is None:
        raise InvalidIdempotencyKey("The Idempotency-Key header is required (send a UUID)")
    try:
        return UUID(idempotency_key.strip())
    except ValueError:
        raise InvalidIdempotencyKey("The Idempotency-Key header must be a valid UUID") from None


IdempotencyKey = Annotated[UUID, Depends(idempotency_key)]


@router.post("", status_code=201, response_model=TaskOut)
def create_task(
    body: TaskCreate, user_id: CurrentUserId, service: TaskServiceDep, response: Response, key: IdempotencyKey
):
    # Turn the validated request into the plain NewTask the service expects.
    outcome = service.create_once(user_id, key, NewTask(**body.model_dump()))
    # FR-3: tell the client where the new task lives. A repeat gets the same one, because it is
    # the same task. (IK-2: same status code and same body, too.)
    response.headers["Location"] = f"/tasks/{outcome.task.id}"
    return outcome.task


@router.get("", response_model=TaskPageOut)
def list_tasks(
    user_id: CurrentUserId,
    service: TaskServiceDep,
    status: TaskStatus | None = None,
    # NR-1. Query(ge=, le=) is the range check. Anything outside it (or not a whole
    # number) fails validation and becomes a 400 with the field named.
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    # "status" is not in the path or a body class, so FastAPI reads it from the
    # query string (?status=done). Typing it as TaskStatus means ?status=banana
    # fails validation and becomes a 400.
    return service.page(user_id, status, limit, offset)


# Paging by cursor, for long lists. GET /tasks (above) is the offset version the brief asks
# for and stays as it is. This one must also come before /{task_id}, like /overdue.
@router.get("/cursor", response_model=TaskCursorPageOut)
def list_tasks_by_cursor(
    user_id: CurrentUserId,
    service: TaskServiceDep,
    status: TaskStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    # Leave it out for the first page. After that, send back the next_cursor you were given.
    cursor: str | None = None,
):
    return service.cursor_page(user_id, status, limit, cursor)


# /overdue and /summary MUST come before /{task_id}. FastAPI tries routes in the
# order they are written, so below it "overdue" would be read as a task id and
# fail with a 400 ("not a number").
@router.get("/overdue", response_model=list[TaskOut])
def list_overdue_tasks(user_id: CurrentUserId, service: TaskServiceDep):
    return service.overdue(user_id)


@router.get("/summary", response_model=TaskSummaryOut)
def task_summary(user_id: CurrentUserId, service: TaskServiceDep):
    return service.summary(user_id)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: int, user_id: CurrentUserId, service: TaskServiceDep):
    # task_id comes from the path. Typed as int, so /tasks/abc is a 400.
    return service.get(user_id, task_id)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(task_id: int, body: TaskUpdate, user_id: CurrentUserId, service: TaskServiceDep):
    # exclude_unset=True keeps only the fields the client actually sent. That is
    # what makes this a partial update: fields left out are not touched.
    # expected_revision (UP-4) is a condition, not a change, so it is passed on separately.
    changes = body.model_dump(exclude_unset=True, exclude={"expected_revision"})
    return service.update(user_id, task_id, changes, body.expected_revision)


@router.delete("/{task_id}", status_code=204)
def delete_task(task_id: int, user_id: CurrentUserId, service: TaskServiceDep):
    # Returns nothing, so the response is 204 with an empty body.
    service.delete(user_id, task_id)
