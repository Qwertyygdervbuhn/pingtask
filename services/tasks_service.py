from datetime import datetime, timedelta
from typing import Any

from config import settings
from db import get_connection


def _row_to_task(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "title": row["title"],
        "priority": row["priority"],
        "deadline": row["deadline"],
        "repeat_rule": row["repeat_rule"] or "none",
        "completed": bool(row["completed"]),
        "pre_notified": bool(row["pre_notified"]),
        "notified": bool(row["notified"]),
        "created_at": row["created_at"],
    }


def list_tasks(
    username: str = settings.default_user,
    only_active: bool = False,
    priority: str | None = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT id, username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
        FROM tasks
        WHERE username = ?
    """
    params: list[Any] = [username]
    if only_active:
        query += " AND completed = 0"
    if priority in {"low", "normal", "high"}:
        query += " AND priority = ?"
        params.append(priority)
    query += " ORDER BY completed ASC, deadline ASC, id DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_task(r) for r in rows]


def get_task(task_id: int, username: str | None = None) -> dict[str, Any] | None:
    query = """
        SELECT id, username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
        FROM tasks WHERE id = ?
    """
    params: list[Any] = [task_id]
    if username:
        query += " AND username = ?"
        params.append(username)

    with get_connection() as conn:
        row = conn.execute(query, params).fetchone()
    return _row_to_task(row) if row else None


def create_task(
    title: str,
    deadline: str,
    priority: str = "normal",
    repeat_rule: str = "none",
    username: str = settings.default_user,
) -> dict[str, Any]:
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Task title cannot be empty")
    rule = repeat_rule if repeat_rule in {"none", "daily", "weekly"} else "none"

    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO tasks (
                username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
            )
            VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?)
            """,
            (username, clean_title, priority, deadline.strip(), rule, now_iso),
        )
        row = conn.execute(
            """
            SELECT id, username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
            FROM tasks WHERE id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()
    return _row_to_task(row)


def _next_repeated_deadline(deadline_str: str, repeat_rule: str) -> str | None:
    if repeat_rule not in {"daily", "weekly"}:
        return None
    try:
        base_dt = datetime.strptime(deadline_str[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        base_dt = datetime.now()
    delta = timedelta(days=1) if repeat_rule == "daily" else timedelta(days=7)
    return (base_dt + delta).strftime("%Y-%m-%dT%H:%M")


def update_task(
    task_id: int,
    title: str | None = None,
    deadline: str | None = None,
    priority: str | None = None,
    repeat_rule: str | None = None,
    username: str | None = None,
) -> dict[str, Any] | None:
    current = get_task(task_id=task_id, username=username)
    if not current:
        return None

    new_title = title.strip() if title is not None else current["title"]
    if not new_title:
        raise ValueError("Task title cannot be empty")

    new_priority = priority if priority in {"low", "normal", "high"} else current["priority"]
    new_repeat = repeat_rule if repeat_rule in {"none", "daily", "weekly"} else current["repeat_rule"]
    new_deadline = deadline.strip() if deadline is not None else current["deadline"]
    deadline_changed = new_deadline != current["deadline"]

    pre_notified_val = 0 if deadline_changed else int(current["pre_notified"])
    notified_val = 0 if deadline_changed else int(current["notified"])

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE tasks
            SET title = ?, priority = ?, deadline = ?, repeat_rule = ?, pre_notified = ?, notified = ?
            WHERE id = ?
            """,
            (new_title, new_priority, new_deadline, new_repeat, pre_notified_val, notified_val, task_id),
        )
    return get_task(task_id=task_id)


def shift_task_deadline(task_id: int, minutes: int | None = None, tomorrow_10: bool = False) -> dict[str, Any] | None:
    current = get_task(task_id=task_id)
    if not current:
        return None

    now = datetime.now()
    if tomorrow_10:
        target = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    else:
        try:
            base = datetime.strptime(current["deadline"][:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            base = now
        target = max(now, base) + timedelta(minutes=minutes or 30)

    new_deadline = target.strftime("%Y-%m-%dT%H:%M")
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE tasks
            SET deadline = ?, completed = 0, pre_notified = 0, notified = 0
            WHERE id = ?
            """,
            (new_deadline, task_id),
        )
    return get_task(task_id=task_id)


def set_task_completed(task_id: int, completed: bool, username: str | None = None) -> dict[str, Any] | None:
    current = get_task(task_id=task_id, username=username)
    if not current:
        return None

    was_completed = current["completed"]
    val = 1 if completed else 0
    with get_connection() as conn:
        conn.execute("UPDATE tasks SET completed = ? WHERE id = ?", (val, task_id))

    if completed and not was_completed and current["repeat_rule"] in {"daily", "weekly"}:
        next_dl = _next_repeated_deadline(current["deadline"], current["repeat_rule"])
        if next_dl:
            create_task(
                title=current["title"],
                deadline=next_dl,
                priority=current["priority"],
                repeat_rule=current["repeat_rule"],
                username=current["username"],
            )

    return get_task(task_id=task_id)


def toggle_task_completed(task_id: int, username: str | None = None) -> dict[str, Any] | None:
    current = get_task(task_id=task_id, username=username)
    if not current:
        return None
    return set_task_completed(task_id=task_id, completed=not current["completed"], username=username)


def delete_task(task_id: int, username: str | None = None) -> bool:
    query = "DELETE FROM tasks WHERE id = ?"
    params: list[Any] = [task_id]
    if username:
        query += " AND username = ?"
        params.append(username)

    with get_connection() as conn:
        cur = conn.execute(query, params)
        return cur.rowcount > 0


def build_digest_text(username: str) -> str:
    now = datetime.now()
    today_prefix = now.strftime("%Y-%m-%d")
    now_str = now.strftime("%Y-%m-%dT%H:%M")

    active = list_tasks(username=username, only_active=True)
    overdue = [t for t in active if t["deadline"] <= now_str]
    today = [t for t in active if t["deadline"].startswith(today_prefix)]
    high = [t for t in active if t["priority"] == "high"]

    lines = [
        f"📊 <b>Сводка PingTask ({username})</b>",
        f"Активных: <b>{len(active)}</b> | На сегодня: <b>{len(today)}</b> | "
        f"Просрочено: <b>{len(overdue)}</b> | Важных (high): <b>{len(high)}</b>",
    ]
    if overdue:
        lines.append("\n<b>⚠️ Просроченные:</b>")
        for t in overdue[:5]:
            lines.append(f"• #{t['id']} {t['title']} (<code>{t['deadline']}</code>)")
    if today:
        lines.append("\n<b>📅 На сегодня:</b>")
        for t in today[:5]:
            lines.append(f"• #{t['id']} {t['title']} (<code>{t['deadline']}</code>)")
    if not active:
        lines.append("\nАктивных задач нет — можно отдыхать.")
    return "\n".join(lines)


def get_pre_due_tasks(window_end_str: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
            FROM tasks
            WHERE completed = 0 AND pre_notified = 0 AND notified = 0 AND deadline <= ?
            ORDER BY deadline ASC
            """,
            (window_end_str,),
        ).fetchall()
    return [_row_to_task(r) for r in rows]


def mark_task_pre_notified(task_id: int) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE tasks SET pre_notified = 1 WHERE id = ?", (task_id,))


def get_due_unnotified_tasks(now_str: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, username, title, priority, deadline, repeat_rule, completed, pre_notified, notified, created_at
            FROM tasks
            WHERE completed = 0 AND notified = 0 AND deadline <= ?
            ORDER BY deadline ASC
            """,
            (now_str,),
        ).fetchall()
    return [_row_to_task(r) for r in rows]


def mark_task_notified(task_id: int) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE tasks SET notified = 1, pre_notified = 1 WHERE id = ?", (task_id,))
