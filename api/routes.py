from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse

from config import settings
from schemas import AuthRequest, QuietHoursUpdate, StatusOut, TaskCreate, TaskOut, TaskUpdate
from services.notify_service import (
    get_user_status,
    get_username_by_session,
    regenerate_link_token,
    register_or_login_user,
    unlink_telegram,
    update_user_preferences,
)
from services.tasks_service import (
    create_task,
    delete_task,
    list_tasks,
    toggle_task_completed,
    update_task,
)

router = APIRouter()
STATIC_INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"


def _resolve_user(authorization: str | None, x_user: str | None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        session_user = get_username_by_session(token)
        if session_user:
            return session_user
    if x_user and x_user.strip():
        return x_user.strip()
    return settings.default_user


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
def api_status(
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    return get_user_status(_resolve_user(authorization, x_user))


@router.put("/api/preferences", response_model=StatusOut)
def api_update_preferences(
    payload: QuietHoursUpdate,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    return update_user_preferences(
        username=_resolve_user(authorization, x_user),
        quiet_enabled=payload.quiet_enabled,
        quiet_start=payload.quiet_start,
        quiet_end=payload.quiet_end,
        digest_time=payload.digest_time,
    )


@router.post("/api/telegram/unlink", response_model=StatusOut)
def api_unlink_telegram(
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    return unlink_telegram(_resolve_user(authorization, x_user))


@router.post("/api/telegram/regenerate-link", response_model=StatusOut)
def api_regenerate_link(
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    return regenerate_link_token(_resolve_user(authorization, x_user))


@router.get("/api/tasks", response_model=list[TaskOut])
def api_list_tasks(
    only_active: bool = False,
    priority: str | None = None,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> list[dict]:
    return list_tasks(
        username=_resolve_user(authorization, x_user),
        only_active=only_active,
        priority=priority,
    )


@router.post("/api/tasks", response_model=TaskOut, status_code=201)
def api_create_task(
    payload: TaskCreate,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    try:
        return create_task(
            title=payload.title,
            deadline=payload.deadline,
            priority=payload.priority,
            repeat_rule=payload.repeat_rule,
            username=_resolve_user(authorization, x_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/api/tasks/{task_id}", response_model=TaskOut)
def api_update_task(
    task_id: int,
    payload: TaskUpdate,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    try:
        updated = update_task(
            task_id=task_id,
            title=payload.title,
            deadline=payload.deadline,
            priority=payload.priority,
            repeat_rule=payload.repeat_rule,
            username=_resolve_user(authorization, x_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@router.post("/api/tasks/{task_id}/toggle", response_model=TaskOut)
def api_toggle_task(
    task_id: int,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    updated = toggle_task_completed(task_id=task_id, username=_resolve_user(authorization, x_user))
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@router.delete("/api/tasks/{task_id}")
def api_delete_task(
    task_id: int,
    authorization: str | None = Header(default=None),
    x_user: str | None = Header(default=None),
) -> dict:
    deleted = delete_task(task_id=task_id, username=_resolve_user(authorization, x_user))
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"deleted": task_id}
