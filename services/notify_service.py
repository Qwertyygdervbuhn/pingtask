import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter

from bot.keyboards import deadline_action_keyboard
from config import settings
from db import get_connection, hash_secret
from services.tasks_service import (
    build_digest_text,
    get_due_unnotified_tasks,
    get_pre_due_tasks,
    list_tasks,
    mark_task_notified,
    mark_task_pre_notified,
)

logger = logging.getLogger("pingtask.notify")


def _is_in_quiet_hours(now_hhmm: str, start: str, end: str) -> bool:
    if not start or not end or len(start) != 5 or len(end) != 5:
        return False
    if start < end:
        return start <= now_hhmm < end
    return now_hhmm >= start or now_hhmm < end


def create_session(username: str, hours: int = 72) -> str:
    token = secrets.token_urlsafe(24)
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO sessions (token, username, expires_at) VALUES (?, ?, ?)",
            (token, username, expires_at),
        )
    return token


def get_username_by_session(token: str | None) -> str | None:
    if not token:
        return None
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_connection() as conn:
        row = conn.execute(
            "SELECT username FROM sessions WHERE token = ? AND expires_at > ?",
            (token, now_iso),
        ).fetchone()
    return row["username"] if row else None


def register_or_login_user(username: str, password: str) -> tuple[bool, str, dict[str, Any]]:
    clean_user = username.strip()
    pwd_hash = hash_secret(password)

    with get_connection() as conn:
        row = conn.execute(
            "SELECT username, password_hash FROM users WHERE username = ?",
            (clean_user,),
        ).fetchone()
        if not row:
            token = secrets.token_urlsafe(10)
            conn.execute(
                "INSERT INTO users (username, password_hash, telegram_id, link_token) VALUES (?, ?, NULL, ?)",
                (clean_user, pwd_hash, token),
            )
            status = get_user_status(clean_user)
            status["session_token"] = create_session(clean_user)
            return True, "Аккаунт создан", status

        if row["password_hash"] and row["password_hash"] != pwd_hash:
            return False, "Неверный пароль для этого пользователя", {}

        if not row["password_hash"]:
            conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (pwd_hash, clean_user))

    status = get_user_status(clean_user)
    status["session_token"] = create_session(clean_user)
    return True, "Вход выполнен", status


def get_user_status(username: str = settings.default_user) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT username, telegram_id, link_token, quiet_enabled, quiet_start, quiet_end, digest_time
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
        if not row:
            token = secrets.token_urlsafe(10)
            conn.execute(
                "INSERT INTO users (username, password_hash, telegram_id, link_token) VALUES (?, ?, NULL, ?)",
                (username, hash_secret("1234"), token),
            )
            return {
                "username": username,
                "telegram_linked": False,
                "telegram_id": None,
                "deep_link": f"https://t.me/{settings.bot_username}?start={token}",
                "quiet_enabled": True,
                "quiet_start": "",
                "quiet_end": "",
                "digest_time": "09:00",
                "session_token": None,
            }

    return {
        "username": row["username"],
        "telegram_linked": row["telegram_id"] is not None,
        "telegram_id": row["telegram_id"],
        "deep_link": f"https://t.me/{settings.bot_username}?start={row['link_token']}",
        "quiet_enabled": bool(row["quiet_enabled"]),
        "quiet_start": row["quiet_start"] or "",
        "quiet_end": row["quiet_end"] or "",
        "digest_time": row["digest_time"] or "09:00",
        "session_token": None,
    }


def get_user_stats(username: str) -> dict[str, int]:
    now_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
    tasks = list_tasks(username=username, only_active=False)
    total = len(tasks)
    completed = sum(1 for t in tasks if t["completed"])
    active = total - completed
    overdue = sum(1 for t in tasks if not t["completed"] and t["deadline"] <= now_str)
    high = sum(1 for t in tasks if not t["completed"] and t["priority"] == "high")
    repeated = sum(1 for t in tasks if t.get("repeat_rule") in {"daily", "weekly"})
    return {
        "total": total,
        "active": active,
        "overdue": overdue,
        "completed": completed,
        "high": high,
        "repeated": repeated,
    }


def set_quiet_hours_enabled(username: str, enabled: bool) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET quiet_enabled = ? WHERE username = ?",
            (1 if enabled else 0, username),
        )
    return get_user_status(username)


def update_quiet_window(username: str, quiet_start: str, quiet_end: str) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET quiet_start = ?, quiet_end = ?, quiet_enabled = 1 WHERE username = ?",
            (quiet_start.strip(), quiet_end.strip(), username),
        )
    return get_user_status(username)


def update_user_preferences(
    username: str,
    quiet_enabled: bool,
    quiet_start: str,
    quiet_end: str,
    digest_time: str,
) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE users
            SET quiet_enabled = ?, quiet_start = ?, quiet_end = ?, digest_time = ?
            WHERE username = ?
            """,
            (1 if quiet_enabled else 0, quiet_start.strip(), quiet_end.strip(), (digest_time or "09:00").strip(), username),
        )
    return get_user_status(username)


def unlink_telegram(username: str) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute("UPDATE users SET telegram_id = NULL WHERE username = ?", (username,))
    return get_user_status(username)


def regenerate_link_token(username: str) -> dict[str, Any]:
    new_token = secrets.token_urlsafe(10)
    with get_connection() as conn:
        conn.execute("UPDATE users SET link_token = ? WHERE username = ?", (new_token, username))
    return get_user_status(username)


def get_username_by_telegram_id(telegram_id: int) -> str:
    with get_connection() as conn:
        row = conn.execute("SELECT username FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
    return row["username"] if row else settings.default_user


def link_telegram_by_token(token: str, telegram_id: int) -> tuple[str | None, str | None]:
    with get_connection() as conn:
        row = conn.execute("SELECT username FROM users WHERE link_token = ?", (token,)).fetchone()
        if not row:
            return None, "invalid_token"
        target_user = row["username"]

        conflict = conn.execute(
            "SELECT username FROM users WHERE telegram_id = ? AND username != ?",
            (telegram_id, target_user),
        ).fetchone()
        if conflict:
            return None, f"already_linked:{conflict['username']}"

        conn.execute("UPDATE users SET telegram_id = ? WHERE username = ?", (telegram_id, target_user))
        return target_user, None


def link_default_user_telegram(telegram_id: int) -> str:
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT username FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if existing:
            return existing["username"]

        conn.execute(
            """
            INSERT INTO users (username, password_hash, telegram_id, link_token)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET telegram_id = COALESCE(users.telegram_id, excluded.telegram_id)
            """,
            (settings.default_user, hash_secret("1234"), telegram_id, secrets.token_urlsafe(10)),
        )
    return settings.default_user


def _get_user_notify_info(username: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT telegram_id, quiet_enabled, quiet_start, quiet_end, digest_time, last_digest_date
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
    return dict(row) if row else None


async def _safe_send(bot: Bot, chat_id: int, text: str, reply_markup: Any = None) -> bool:
    for attempt in range(3):
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return True
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
        except Exception as exc:
            logger.warning("Send failed (attempt %s): %s", attempt + 1, exc)
            await asyncio.sleep(1)
    return False


async def dispatch_due_notifications(bot: Bot, now_str: str, pre_window_str: str) -> int:
    sent_count = 0
    now_dt = datetime.now()
    now_hhmm = now_dt.strftime("%H:%M")
    today_date = now_dt.strftime("%Y-%m-%d")

    for task in get_pre_due_tasks(window_end_str=pre_window_str):
        info = _get_user_notify_info(task["username"])
        if not info or not info["telegram_id"]:
            continue
        if bool(info.get("quiet_enabled", 1)) and _is_in_quiet_hours(
            now_hhmm, info["quiet_start"] or "", info["quiet_end"] or ""
        ):
            continue

        text = (
            f"⏳ <b>Скоро дедлайн задачи #{task['id']} (через ~15 мин)</b>\n"
            f"<b>Задача:</b> {task['title']}\n"
            f"<b>Приоритет:</b> {task['priority']}\n"
            f"<b>Дедлайн:</b> <code>{task['deadline']}</code>"
        )
        if await _safe_send(bot, info["telegram_id"], text, deadline_action_keyboard(task["id"])):
            mark_task_pre_notified(task["id"])
            sent_count += 1

    for task in get_due_unnotified_tasks(now_str=now_str):
        info = _get_user_notify_info(task["username"])
        if not info or not info["telegram_id"]:
            continue
        if bool(info.get("quiet_enabled", 1)) and _is_in_quiet_hours(
            now_hhmm, info["quiet_start"] or "", info["quiet_end"] or ""
        ):
            continue

        text = (
            f"⏰ <b>Наступил дедлайн задачи #{task['id']}</b>\n"
            f"<b>Задача:</b> {task['title']}\n"
            f"<b>Приоритет:</b> {task['priority']}\n"
            f"<b>Дедлайн:</b> <code>{task['deadline']}</code>"
        )
        if await _safe_send(bot, info["telegram_id"], text, deadline_action_keyboard(task["id"])):
            mark_task_notified(task["id"])
            sent_count += 1

    with get_connection() as conn:
        users = conn.execute(
            "SELECT username, telegram_id, digest_time, last_digest_date FROM users WHERE telegram_id IS NOT NULL"
        ).fetchall()

    for u in users:
        target_time = (u["digest_time"] or "09:00").strip()
        if u["last_digest_date"] == today_date or now_hhmm < target_time:
            continue
        if await _safe_send(bot, u["telegram_id"], build_digest_text(u["username"])):
            with get_connection() as conn:
                conn.execute(
                    "UPDATE users SET last_digest_date = ? WHERE username = ?",
                    (today_date, u["username"]),
                )
            sent_count += 1

    return sent_count
