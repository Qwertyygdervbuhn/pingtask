from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse

from config import settings
from schemas import AuthRequest, StatusOut, TaskCreate, TaskOut, TaskUpdate
from services.notify_service import get_user_status, register_or_login_user
from services.tasks_service import (
    create_task,
    delete_task,
    list_tasks,
    toggle_task_completed,
    update_task,
)

router = APIRouter()
STATIC_INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"


def _user(x_user: str | None) -> str:
    return (x_user or settings.default_user).strip() or settings.default_user


@router.get("/", include_in_schema=False)
def index_page() -> FileResponse:
    return FileResponse(STATIC_INDEX)


@router.post("/api/auth", response_model=StatusOut)
def api_auth(payload: AuthRequest) -> dict:
    ok, msg, data = register_or_login_user(username=payload.username, password=payload.password)
    if not ok:
        raise HTTPException(status_code=401, detail=msg)
    return data


@router.get("/api/status", response_model=StatusOut)
def api_status(x_user: str | None = Header(default=None)) -> dict:
    return get_user_status(_user(x_user))


@router.get("/api/tasks", response_model=list[TaskOut])
def api_list_tasks(
    only_active: bool = False,
    priority: str | None = None,
    x_user: str | None = Header(default=None),
) -> list[dict]:
    return list_tasks(username=_user(x_user), only_active=only_active, priority=priority)


@router.post("/api/tasks", response_model=TaskOut, status_code=201)
def api_create_task(payload: TaskCreate, x_user: str | None = Header(default=None)) -> dict:
    try:
        return create_task(
            title=payload.title,
            deadline=payload.deadline,
            priority=payload.priority,
            username=_user(x_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/api/tasks/{task_id}", response_model=TaskOut)
def api_update_task(
    task_id: int,
    payload: TaskUpdate,
    x_user: str | None = Header(default=None),
) -> dict:
    try:
        updated = update_task(
            task_id=task_id,
            title=payload.title,
            deadline=payload.deadline,
            priority=payload.priority,
            username=_user(x_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@router.post("/api/tasks/{task_id}/toggle", response_model=TaskOut)
def api_toggle_task(task_id: int, x_user: str | None = Header(default=None)) -> dict:
    updated = toggle_task_completed(task_id=task_id, username=_user(x_user))
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@router.delete("/api/tasks/{task_id}")
def api_delete_task(task_id: int, x_user: str | None = Header(default=None)) -> dict:
    deleted = delete_task(task_id=task_id, username=_user(x_user))
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"deleted": task_id}