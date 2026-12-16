from datetime import datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.keyboards import (
    active_task_keyboard,
    cancel_reply_keyboard,
    completed_task_keyboard,
    deadline_presets_keyboard,
    main_menu_keyboard,
    priority_keyboard,
)
from services.notify_service import (
    get_user_status,
    link_default_user_telegram,
    link_telegram_by_token,
)
from services.tasks_service import (
    create_task,
    delete_task,
    list_tasks,
    set_task_completed,
)

router = Router()

PRIORITY_BADGE = {
    "high": "🔴 high",
    "normal": "🟡 normal",
    "low": "🟢 low",
}


class CreateTaskStates(StatesGroup):
    waiting_title = State()
    waiting_priority = State()
    waiting_deadline = State()


def _parse_deadline(raw: str) -> str | None:
    cleaned = raw.strip()
    now = datetime.now()

    presets = {
        "+10m": now + timedelta(minutes=10),
        "10m": now + timedelta(minutes=10),
        "+15m": now + timedelta(minutes=15),
        "15m": now + timedelta(minutes=15),
        "+1h": now + timedelta(hours=1),
        "1h": now + timedelta(hours=1),
        "+3h": now + timedelta(hours=3),
        "3h": now + timedelta(hours=3),
    }
    lowered = cleaned.lower()
    if lowered in presets:
        return presets[lowered].strftime("%Y-%m-%dT%H:%M")

    if lowered in {"tomorrow10", "завтра 10:00"}:
        tomorrow = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        return tomorrow.strftime("%Y-%m-%dT%H:%M")

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            continue
    return None


def _shift_deadline_iso(current_deadline: str, minutes: int) -> str:
    try:
        base_dt = datetime.strptime(current_deadline[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        base_dt = datetime.now()
    shifted = max(datetime.now(), base_dt) + timedelta(minutes=minutes)
    return shifted.strftime("%Y-%m-%dT%H:%M")


def _update_task_deadline_in_db(task_id: int, new_deadline: str) -> dict | None:
    from db import get_connection
    from services.tasks_service import _row_to_task

    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE tasks SET deadline = ?, notified = 0, completed = 0 WHERE id = ?",
            (new_deadline, task_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            """
            SELECT id, username, title, priority, deadline, completed, notified, created_at
            FROM tasks WHERE id = ?
            """,
            (task_id,),
        ).fetchone()
    return _row_to_task(row)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not message.from_user:
        return

    parts = (message.text or "").split(maxsplit=1)
    token = parts[1].strip() if len(parts) > 1 else ""

    if token:
        linked_user = link_telegram_by_token(token=token, telegram_id=message.from_user.id)
        if linked_user:
            await message.answer(
                f"Профиль <b>{linked_user}</b> привязан к Telegram.\n"
                "Выберите раздел в главном меню ниже.",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return

    default_user = link_default_user_telegram(telegram_id=message.from_user.id)
    await message.answer(
        f"Главное меню <b>PingTask</b> (профиль: <code>{default_user}</code>).\n"
        "Управляйте задачами через кнопки ниже.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text.in_({"🧭 Главное меню", "❌ Отменить ввод"}))
@router.message(Command("cancel"))
async def show_main_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Главное меню PingTask</b>\nВыберите нужный раздел:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("new"))
@router.message(F.text == "➕ Создать задачу")
async def start_create_task(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(CreateTaskStates.waiting_title)
    await message.answer(
        "Шаг 1/3: введите <b>название задачи</b> или нажмите «❌ Отменить ввод».",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(CreateTaskStates.waiting_title)
async def step_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title:
        await message.answer("Название не может быть пустым. Введите текст задачи:")
        return

    await state.update_data(title=title)
    await state.set_state(CreateTaskStates.waiting_priority)
    await message.answer(
        "Шаг 2/3: выберите <b>приоритет</b>:",
        parse_mode="HTML",
        reply_markup=priority_keyboard(),
    )


@router.callback_query(CreateTaskStates.waiting_priority, F.data == "newtask:cancel")
@router.callback_query(CreateTaskStates.waiting_deadline, F.data == "newtask:cancel")
async def cancel_create_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text("Создание задачи отменено.")
        await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
    await callback.answer("Отменено")


@router.callback_query(CreateTaskStates.waiting_priority, F.data.startswith("newprio:"))
async def step_priority(callback: CallbackQuery, state: FSMContext) -> None:
    priority = callback.data.split(":", 1)[1]
    await state.update_data(priority=priority)
    await state.set_state(CreateTaskStates.waiting_deadline)

    if callback.message:
        await callback.message.edit_text(
            f"Шаг 3/3: выберите <b>дедлайн</b> кнопкой или напишите дату вручную "
            f"(форматы: <code>YYYY-MM-DD HH:MM</code>, <code>DD.MM.YYYY HH:MM</code>, <code>+10m</code>):",
            parse_mode="HTML",
            reply_markup=deadline_presets_keyboard(),
        )
    await callback.answer()


@router.callback_query(CreateTaskStates.waiting_deadline, F.data == "newdl:manual")
async def ask_manual_deadline(callback: CallbackQuery) -> None:
    sample = (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    if callback.message:
        await callback.message.answer(
            f"Напишите дату и время дедлайна, например <code>{sample}</code>:",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
    await callback.answer()


@router.callback_query(CreateTaskStates.waiting_deadline, F.data.startswith("newdl:"))
async def preset_deadline_callback(callback: CallbackQuery, state: FSMContext) -> None:
    preset_key = callback.data.split(":", 1)[1]
    iso_deadline = _parse_deadline(preset_key)
    if not iso_deadline:
        await callback.answer("Не удалось рассчитать время", show_alert=True)
        return

    data = await state.get_data()
    task = create_task(
        title=data["title"],
        priority=data.get("priority", "normal"),
        deadline=iso_deadline,
    )
    await state.clear()

    badge = PRIORITY_BADGE.get(task["priority"], task["priority"])
    if callback.message:
        await callback.message.edit_text(
            f"✅ Задача <b>#{task['id']} {task['title']}</b> создана\n"
            f"Приоритет: {badge}\n"
            f"Дедлайн: <code>{task['deadline']}</code>",
            parse_mode="HTML",
        )
        await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
    await callback.answer("Задача сохранена")


@router.message(CreateTaskStates.waiting_deadline)
async def step_deadline_text(message: Message, state: FSMContext) -> None:
    iso_deadline = _parse_deadline(message.text or "")
    if not iso_deadline:
        await message.answer(
            "Неверный формат даты. Используйте кнопки выше или введите как <code>2026-12-16 14:30</code>:",
            parse_mode="HTML",
            reply_markup=deadline_presets_keyboard(),
        )
        return

    data = await state.get_data()
    task = create_task(
        title=data["title"],
        priority=data.get("priority", "normal"),
        deadline=iso_deadline,
    )
    await state.clear()

    badge = PRIORITY_BADGE.get(task["priority"], task["priority"])
    await message.answer(
        f"✅ Задача <b>#{task['id']} {task['title']}</b> создана.\n"
        f"Приоритет: {badge}\n"
        f"Дедлайн: <code>{task['deadline']}</code>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("tasks"))
@router.message(F.text == "📋 Активные задачи")
async def show_active_tasks(message: Message) -> None:
    tasks = [t for t in list_tasks(only_active=True)]
    if not tasks:
        await message.answer("Активных задач нет.", reply_markup=main_menu_keyboard())
        return

    await message.answer(f"<b>Активные задачи ({len(tasks)}):</b>", parse_mode="HTML", reply_markup=main_menu_keyboard())
    for task in tasks[:10]:
        badge = PRIORITY_BADGE.get(task["priority"], task["priority"])
        text = (
            f"<b>#{task['id']} {task['title']}</b>\n"
            f"Приоритет: {badge} | Дедлайн: <code>{task['deadline']}</code>"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=active_task_keyboard(task["id"]))


@router.message(F.text == "✅ Выполненные")
async def show_completed_tasks(message: Message) -> None:
    tasks = [t for t in list_tasks(only_active=False) if t["completed"]]
    if not tasks:
        await message.answer("Выполненных задач пока нет.", reply_markup=main_menu_keyboard())
        return

    await message.answer(f"<b>Выполненные задачи ({len(tasks)}):</b>", parse_mode="HTML", reply_markup=main_menu_keyboard())
    for task in tasks[:10]:
        text = (
            f"<s>#{task['id']} {task['title']}</s>\n"
            f"Дедлайн был: <code>{task['deadline']}</code>"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=completed_task_keyboard(task["id"]))


@router.message(F.text == "⏰ Просроченные")
async def show_overdue_tasks(message: Message) -> None:
    now_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
    tasks = [t for t in list_tasks(only_active=True) if t["deadline"] <= now_str]
    if not tasks:
        await message.answer("Просроченных задач нет.", reply_markup=main_menu_keyboard())
        return

    await message.answer(f"<b>Просроченные задачи ({len(tasks)}):</b>", parse_mode="HTML", reply_markup=main_menu_keyboard())
    for task in tasks[:10]:
        badge = PRIORITY_BADGE.get(task["priority"], task["priority"])
        text = (
            f"⚠️ <b>#{task['id']} {task['title']}</b>\n"
            f"Приоритет: {badge} | Дедлайн: <code>{task['deadline']}</code>"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=active_task_keyboard(task["id"]))


@router.message(F.text == "🔗 Привязка TG")
async def show_link_status(message: Message) -> None:
    status = get_user_status()
    linked_line = (
        f"Статус: <b>привязан</b> (ID: <code>{status['telegram_id']}</code>)"
        if status["telegram_linked"]
        else "Статус: <b>не привязан</b>"
    )
    await message.answer(
        f"<b>Привязка аккаунта PingTask</b>\n"
        f"Профиль: <code>{status['username']}</code>\n"
        f"{linked_line}\n"
        f"Ссылка для привязки: <code>{status['deep_link']}</code>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.callback_query(F.data.startswith("task:done:"))
async def cb_task_done(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = set_task_completed(task_id=task_id, completed=True)
    if not updated:
        await callback.answer("Задача не найдена", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            f"✅ Задача <b>#{updated['id']} {updated['title']}</b> отмечена выполненной.",
            parse_mode="HTML",
            reply_markup=completed_task_keyboard(updated["id"]),
        )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("task:reopen:"))
async def cb_task_reopen(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = set_task_completed(task_id=task_id, completed=False)
    if not updated:
        await callback.answer("Задача не найдена", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            f"↩️ Задача <b>#{updated['id']} {updated['title']}</b> возвращена в активные.\n"
            f"Дедлайн: <code>{updated['deadline']}</code>",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("Возвращено в работу")


@router.callback_query(F.data.startswith("task:snooze30:"))
async def cb_task_snooze30(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    current_tasks = [t for t in list_tasks(only_active=False) if t["id"] == task_id]
    if not current_tasks:
        await callback.answer("Задача не найдена", show_alert=True)
        return

    new_deadline = _shift_deadline_iso(current_tasks[0]["deadline"], minutes=30)
    updated = _update_task_deadline_in_db(task_id=task_id, new_deadline=new_deadline)
    if not updated:
        await callback.answer("Ошибка переноса", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            f"⏰ Задача <b>#{updated['id']} {updated['title']}</b> перенесена на 30 минут.\n"
            f"Новый дедлайн: <code>{updated['deadline']}</code>",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("Перенесено на +30 мин")


@router.callback_query(F.data.startswith("task:del:"))
async def cb_task_delete(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    deleted = delete_task(task_id=task_id)
    if not deleted:
        await callback.answer("Задача уже удалена", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(f"🗑 Задача <b>#{task_id}</b> удалена.", parse_mode="HTML")
    await callback.answer("Удалено")


@router.message()
async def fallback_menu_hint(message: Message) -> None:
    await message.answer(
        "Используйте кнопки главного меню ниже для навигации:",
        reply_markup=main_menu_keyboard(),
    )