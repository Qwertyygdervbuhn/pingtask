import secrets
from typing import Any

from aiogram import Bot

from bot.keyboards import deadline_action_keyboard
from config import settings
from db import get_connection, hash_secret
from services.tasks_service import (
    get_due_unnotified_tasks,
    get_pre_due_tasks,
    mark_task_notified,
    mark_task_pre_notified,
)


def register_or_login_user(username: str, password: str) -> tuple[bool, str, dict[str, Any]]:
    clean_user = username.strip()
    pwd_hash = hash_secret(password)

    with get_connection() as conn:
        row = conn.execute(
            "SELECT username, password_hash, telegram_id, link_token FROM users WHERE username = ?",
            (clean_user,),
        ).fetchone()
        if not row:
            token = secrets.token_urlsafe(10)
            conn.execute(
                "INSERT INTO users (username, password_hash, telegram_id, link_token) VALUES (?, ?, NULL, ?)",
                (clean_user, pwd_hash, token),
            )
            return True, "Аккаунт создан", get_user_status(clean_user)

        if row["password_hash"] and row["password_hash"] != pwd_hash:
            return False, "Неверный пароль для этого пользователя", {}

        if not row["password_hash"]:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                (pwd_hash, clean_user),
            )

    return True, "Вход выполнен", get_user_status(clean_user)


def get_user_status(username: str = settings.default_user) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT username, telegram_id, link_token FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if not row:
            token = secrets.token_urlsafe(10)
            conn.execute(
                "INSERT INTO users (username, password_hash, telegram_id, link_token) VALUES (?, ?, NULL, ?)",
                (username, hash_secret("1234"), token),
            )
            telegram_id = None
        else:
            telegram_id = row["telegram_id"]
            token = row["link_token"]

    return {
        "username": username,
        "telegram_linked": telegram_id is not None,
        "telegram_id": telegram_id,
        "deep_link": f"https://t.me/{settings.bot_username}?start={token}",
    }


def get_username_by_telegram_id(telegram_id: int) -> str:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT username FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
    return row["username"] if row else settings.default_user


def link_telegram_by_token(token: str, telegram_id: int) -> str | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT username FROM users WHERE link_token = ?", (token,)
        ).fetchone()
        if not row:
            return None
        username = row["username"]
        conn.execute("UPDATE users SET telegram_id = NULL WHERE telegram_id = ?", (telegram_id,))
        conn.execute(
            "UPDATE users SET telegram_id = ? WHERE username = ?",
            (telegram_id, username),
        )
        return username


def link_default_user_telegram(telegram_id: int) -> str:
    existing = get_username_by_telegram_id(telegram_id)
    if existing != settings.default_user:
        return existing

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO users (username, password_hash, telegram_id, link_token)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET telegram_id = excluded.telegram_id
            """,
            (settings.default_user, hash_secret("1234"), telegram_id, secrets.token_urlsafe(10)),
        )
    return settings.default_user


def get_linked_telegram_id(username: str) -> int | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT telegram_id FROM users WHERE username = ?", (username,)
        ).fetchone()
    return row["telegram_id"] if row and row["telegram_id"] else None


async def dispatch_due_notifications(bot: Bot, now_str: str, pre_window_str: str) -> int:
    sent_count = 0

    for task in get_pre_due_tasks(window_end_str=pre_window_str):
        telegram_id = get_linked_telegram_id(task["username"])
        if not telegram_id:
            continue
        text = (
            f"⏳ <b>Скоро дедлайн задачи #{task['id']} (через ~15 мин)</b>\n"
            f"<b>Пользователь:</b> <code>{task['username']}</code>\n"
            f"<b>Задача:</b> {task['title']}\n"
            f"<b>Приоритет:</b> {task['priority']}\n"
            f"<b>Дедлайн:</b> <code>{task['deadline']}</code>"
        )
        await bot.send_message(
            chat_id=telegram_id,
            text=text,
            parse_mode="HTML",
            reply_markup=deadline_action_keyboard(task["id"]),
        )
        mark_task_pre_notified(task["id"])
        sent_count += 1

    for task in get_due_unnotified_tasks(now_str=now_str):
        telegram_id = get_linked_telegram_id(task["username"])
        if not telegram_id:
            continue
        text = (
            f"⏰ <b>Наступил дедлайн задачи #{task['id']}</b>\n"
            f"<b>Пользователь:</b> <code>{task['username']}</code>\n"
            f"<b>Задача:</b> {task['title']}\n"
            f"<b>Приоритет:</b> {task['priority']}\n"
            f"<b>Дедлайн:</b> <code>{task['deadline']}</code>"
        )
        await bot.send_message(
            chat_id=telegram_id,
            text=text,
            parse_mode="HTML",
            reply_markup=deadline_action_keyboard(task["id"]),
        )
        mark_task_notified(task["id"])
        sent_count += 1

    return sent_count