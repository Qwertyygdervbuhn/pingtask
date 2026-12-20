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
    confirm_delete_keyboard,
    deadline_presets_keyboard,
    main_menu_keyboard,
    priority_keyboard,
    settings_keyboard,
)
from services.notify_service import (
    get_user_stats,
    get_user_status,
    get_username_by_telegram_id,
    link_default_user_telegram,
    link_telegram_by_token,
    set_quiet_hours_enabled,
    update_quiet_window,
)
from services.tasks_service import (
    build_digest_text,
    create_task,
    delete_task,
    get_task,
    list_tasks,
    set_task_completed,
    shift_task_deadline,
    update_task,
)

router = Router()

PRIORITY_BADGE = {
    "high": "🔴 high",
    "normal": "🟡 normal",
    "low": "🟢 low",
}

PAGE_SIZE = 5


class TaskFlowStates(StatesGroup):
    waiting_title = State()
    waiting_priority = State()
    waiting_deadline = State()
    editing_title = State()
    editing_priority = State()
    editing_quiet_window = State()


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
        return (
            (now + timedelta(days=1))
            .replace(hour=10, minute=0, second=0, microsecond=0)
            .strftime("%Y-%m-%dT%H:%M")
        )

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            continue
    return None


def _owner(event: Message | CallbackQuery) -> str:
    user = event.from_user
    if not user:
        return get_username_by_telegram_id(0)
    return get_username_by_telegram_id(user.id)


def _format_task_card(task: dict) -> str:
    badge = PRIORITY_BADGE.get(task["priority"], task["priority"])
    repeat = task.get("repeat_rule") or "none"
    repeat_line = f" | Повтор: <code>{repeat}</code>" if repeat != "none" else ""
    return (
        f"<b>#{task['id']} {task['title']}</b>\n"
        f"Приоритет: {badge} | Дедлайн: <code>{task['deadline']}</code>{repeat_line}"
    )


def _render_settings_text(username: str) -> str:
    st = get_user_status(username)
    stats = get_user_stats(username)
    quiet_enabled = bool(st.get("quiet_enabled", True))
    quiet_state = "включены" if quiet_enabled else "выключены"
    window = (
        f"{st['quiet_start']}–{st['quiet_end']}"
        if st["quiet_start"] and st["quiet_end"]
        else "не задан"
    )
    tg_state = (
        f"привязан (<code>{st['telegram_id']}</code>)"
        if st["telegram_linked"]
        else "не привязан"
    )
    return (
        f"<b>⚙️ Настройки и статистика</b>\n"
        f"Аккаунт: <code>{username}</code> | Telegram: {tg_state}\n\n"
        f"<b>Статистика задач:</b>\n"
        f"• Всего: <b>{stats['total']}</b> | Активных: <b>{stats['active']}</b>\n"
        f"• Просрочено: <b>{stats['overdue']}</b> | Выполнено: <b>{stats['completed']}</b>\n"
        f"• Важных (high): <b>{stats['high']}</b> | Повторяющихся: <b>{stats['repeated']}</b>\n\n"
        f"<b>Тихие часы:</b> <b>{quiet_state}</b> (интервал: <code>{window}</code>)\n"
        f"<b>Дайджест:</b> <code>{st['digest_time']}</code>"
    )


async def _send_paginated_tasks(
    message: Message,
    header: str,
    tasks: list[dict],
    page: int = 0,
    completed_mode: bool = False,
) -> None:
    if not tasks:
        await message.answer("Задач нет.", reply_markup=main_menu_keyboard())
        return

    total_pages = max(1, (len(tasks) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = tasks[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    await message.answer(
        f"<b>{header}</b> (всего: {len(tasks)}, стр. {page + 1}/{total_pages})",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    for task in chunk:
        if completed_mode:
            text = f"<s>#{task['id']} {task['title']}</s>\nДедлайн: <code>{task['deadline']}</code>"
            kb = completed_task_keyboard(task["id"])
        else:
            text = _format_task_card(task)
            kb = active_task_keyboard(task["id"])
        await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not message.from_user:
        return

    parts = (message.text or "").split(maxsplit=1)
    token = parts[1].strip() if len(parts) > 1 else ""

    if token:
        linked_user, err = link_telegram_by_token(token=token, telegram_id=message.from_user.id)
        if linked_user:
            await message.answer(
                f"Профиль <b>{linked_user}</b> привязан к Telegram.\n"
                "Выберите раздел в главном меню ниже.",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return
        if err and err.startswith("already_linked:"):
            other_user = err.split(":", 1)[1]
            await message.answer(
                f"Этот Telegram уже привязан к аккаунту <b>{other_user}</b>. "
                "Сначала отвяжите его на сайте.",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return
        await message.answer(
            "Ссылка привязки недействительна или устарела. Сгенерируйте новую на сайте.",
            reply_markup=main_menu_keyboard(),
        )
        return

    active_user = link_default_user_telegram(telegram_id=message.from_user.id)
    await message.answer(
        f"Главное меню <b>PingTask</b> (аккаунт: <code>{active_user}</code>).",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text.in_({"🧭 Главное меню", "❌ Отменить ввод"}))
@router.message(Command("cancel"))
async def cmd_menu_or_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Главное меню PingTask</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("new"))
@router.message(F.text == "➕ Создать задачу")
async def start_create(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(TaskFlowStates.waiting_title)
    await message.answer(
        "Шаг 1/3: введите <b>название задачи</b>:",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(TaskFlowStates.waiting_title)
async def on_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title:
        await message.answer("Название не должно быть пустым:")
        return
    await state.update_data(title=title)
    await state.set_state(TaskFlowStates.waiting_priority)
    await message.answer(
        "Шаг 2/3: выберите <b>приоритет</b>:",
        parse_mode="HTML",
        reply_markup=priority_keyboard(),
    )


@router.callback_query(F.data == "newtask:cancel")
async def on_cancel_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text("Действие отменено.")
        await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
    await callback.answer("Отменено")


@router.callback_query(TaskFlowStates.waiting_priority, F.data.startswith("newprio:"))
async def on_priority(callback: CallbackQuery, state: FSMContext) -> None:
    priority = callback.data.split(":", 1)[1]
    await state.update_data(priority=priority)
    await state.set_state(TaskFlowStates.waiting_deadline)
    if callback.message:
        await callback.message.edit_text(
            "Шаг 3/3: выберите <b>дедлайн</b> или введите вручную "
            "(<code>YYYY-MM-DD HH:MM</code>, <code>DD.MM.YYYY HH:MM</code>, <code>+15m</code>):",
            parse_mode="HTML",
            reply_markup=deadline_presets_keyboard(),
        )
    await callback.answer()


@router.callback_query(TaskFlowStates.waiting_deadline, F.data == "newdl:manual")
async def on_manual_deadline(callback: CallbackQuery) -> None:
    sample = (datetime.now() + timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M")
    if callback.message:
        await callback.message.answer(
            f"Введите дедлайн, например <code>{sample}</code>:",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
    await callback.answer()


@router.callback_query(TaskFlowStates.waiting_deadline, F.data.startswith("newdl:"))
async def on_preset_deadline(callback: CallbackQuery, state: FSMContext) -> None:
    iso_dl = _parse_deadline(callback.data.split(":", 1)[1])
    if not iso_dl:
        await callback.answer("Ошибка даты", show_alert=True)
        return
    data = await state.get_data()
    task = create_task(
        title=data["title"],
        priority=data.get("priority", "normal"),
        deadline=iso_dl,
        username=_owner(callback),
    )
    await state.clear()
    if callback.message:
        await callback.message.edit_text(f"✅ Создано:\n{_format_task_card(task)}", parse_mode="HTML")
        await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
    await callback.answer("Сохранено")


@router.message(TaskFlowStates.waiting_deadline)
async def on_text_deadline(message: Message, state: FSMContext) -> None:
    iso_dl = _parse_deadline(message.text or "")
    if not iso_dl:
        await message.answer(
            "Неверный формат. Пример: <code>2026-12-20 14:30</code> или <code>+15m</code>:",
            parse_mode="HTML",
            reply_markup=deadline_presets_keyboard(),
        )
        return
    data = await state.get_data()
    task = create_task(
        title=data["title"],
        priority=data.get("priority", "normal"),
        deadline=iso_dl,
        username=_owner(message),
    )
    await state.clear()
    await message.answer(
        f"✅ Создано:\n{_format_task_card(task)}",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("tasks"))
@router.message(F.text == "📋 Активные задачи")
async def cmd_active(message: Message) -> None:
    tasks = list_tasks(username=_owner(message), only_active=True)
    await _send_paginated_tasks(message, "Активные задачи", tasks)


@router.message(F.text == "🔴 Важные (high)")
async def cmd_high(message: Message) -> None:
    tasks = list_tasks(username=_owner(message), only_active=True, priority="high")
    await _send_paginated_tasks(message, "Важные задачи", tasks)


@router.message(F.text == "⏰ Просроченные")
async def cmd_overdue(message: Message) -> None:
    now_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
    tasks = [t for t in list_tasks(username=_owner(message), only_active=True) if t["deadline"] <= now_str]
    await _send_paginated_tasks(message, "Просроченные задачи", tasks)


@router.message(F.text == "✅ Выполненные")
async def cmd_done(message: Message) -> None:
    tasks = [t for t in list_tasks(username=_owner(message), only_active=False) if t["completed"]]
    await _send_paginated_tasks(message, "Выполненные задачи", tasks, completed_mode=True)


@router.message(Command("digest"))
@router.message(F.text == "📊 Сводка")
async def cmd_digest(message: Message) -> None:
    await message.answer(
        build_digest_text(_owner(message)),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text == "⚙️ Настройки")
async def cmd_settings(message: Message, state: FSMContext) -> None:
    await state.clear()
    owner = _owner(message)
    st = get_user_status(owner)
    await message.answer(
        _render_settings_text(owner),
        parse_mode="HTML",
        reply_markup=settings_keyboard(bool(st.get("quiet_enabled", True))),
    )


@router.callback_query(F.data == "settings:refresh")
async def cb_settings_refresh(callback: CallbackQuery) -> None:
    owner = _owner(callback)
    st = get_user_status(owner)
    if callback.message:
        await callback.message.edit_text(
            _render_settings_text(owner),
            parse_mode="HTML",
            reply_markup=settings_keyboard(bool(st.get("quiet_enabled", True))),
        )
    await callback.answer("Обновлено")


@router.callback_query(F.data == "settings:quiet_toggle")
async def cb_quiet_toggle(callback: CallbackQuery) -> None:
    owner = _owner(callback)
    current = get_user_status(owner)
    next_state = not bool(current.get("quiet_enabled", True))
    updated = set_quiet_hours_enabled(owner, next_state)
    if callback.message:
        await callback.message.edit_text(
            _render_settings_text(owner),
            parse_mode="HTML",
            reply_markup=settings_keyboard(bool(updated.get("quiet_enabled", True))),
        )
    await callback.answer("Тихие часы включены" if next_state else "Тихие часы выключены")


@router.callback_query(F.data.startswith("settings:quiet_preset:"))
async def cb_quiet_preset(callback: CallbackQuery) -> None:
    owner = _owner(callback)
    raw_range = callback.data.split(":", 2)[2]
    start, end = raw_range.split("-", 1)
    updated = update_quiet_window(owner, start, end)
    if callback.message:
        await callback.message.edit_text(
            _render_settings_text(owner),
            parse_mode="HTML",
            reply_markup=settings_keyboard(bool(updated.get("quiet_enabled", True))),
        )
    await callback.answer(f"Интервал {start}–{end}")


@router.callback_query(F.data == "settings:quiet_custom")
async def cb_quiet_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TaskFlowStates.editing_quiet_window)
    if callback.message:
        await callback.message.answer(
            "Введите интервал тихих часов в формате <code>HH:MM-HH:MM</code>, например <code>22:30-07:30</code>:",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
    await callback.answer()


@router.message(TaskFlowStates.editing_quiet_window)
async def on_quiet_window_text(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("–", "-")
    parts = raw.split("-")
    if len(parts) != 2:
        await message.answer("Формат неверный. Пример: <code>22:30-07:30</code>", parse_mode="HTML")
        return
    start, end = parts[0].strip(), parts[1].strip()
    try:
        datetime.strptime(start, "%H:%M")
        datetime.strptime(end, "%H:%M")
    except ValueError:
        await message.answer("Время должно быть в формате <code>HH:MM-HH:MM</code>.", parse_mode="HTML")
        return

    owner = _owner(message)
    updated = update_quiet_window(owner, start, end)
    await state.clear()
    await message.answer(
        _render_settings_text(owner),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    await message.answer(
        "Управление тихими часами:",
        reply_markup=settings_keyboard(bool(updated.get("quiet_enabled", True))),
    )


@router.message(F.text == "🔗 Привязка TG")
async def cmd_link(message: Message) -> None:
    st = get_user_status(_owner(message))
    state_txt = (
        f"привязан (ID: <code>{st['telegram_id']}</code>)"
        if st["telegram_linked"]
        else "не привязан"
    )
    quiet_state = "вкл" if st.get("quiet_enabled", True) else "выкл"
    quiet_txt = (
        f"{quiet_state}, {st['quiet_start']}–{st['quiet_end']}"
        if st["quiet_start"] and st["quiet_end"]
        else f"{quiet_state}, интервал не задан"
    )
    await message.answer(
        f"<b>Аккаунт:</b> <code>{st['username']}</code>\n"
        f"<b>Статус:</b> {state_txt}\n"
        f"<b>Тихие часы:</b> {quiet_txt} | <b>Дайджест:</b> {st['digest_time']}\n"
        f"<b>Ссылка:</b> <code>{st['deep_link']}</code>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.callback_query(F.data.startswith("task:done:"))
async def cb_done(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    owner = _owner(callback)
    before = get_task(task_id=task_id, username=owner)
    updated = set_task_completed(task_id=task_id, completed=True, username=owner)
    if not updated:
        await callback.answer("Не найдено", show_alert=True)
        return

    extra = ""
    if before and before.get("repeat_rule") in {"daily", "weekly"}:
        extra = f"\n🔁 Создан следующий повтор ({before['repeat_rule']})."

    if callback.message:
        await callback.message.edit_text(
            f"✅ Выполнено:\n{_format_task_card(updated)}{extra}",
            parse_mode="HTML",
            reply_markup=completed_task_keyboard(updated["id"]),
        )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("task:reopen:"))
async def cb_reopen(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = set_task_completed(task_id=task_id, completed=False, username=_owner(callback))
    if not updated:
        await callback.answer("Не найдено", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            f"↩️ В работе:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("Возвращено")


@router.callback_query(F.data.startswith("task:snooze30:"))
async def cb_snooze30(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = shift_task_deadline(task_id=task_id, minutes=30)
    if not updated:
        await callback.answer("Не найдено", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            f"⏰ Перенесено на +30 мин:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("+30 мин")


@router.callback_query(F.data.startswith("task:snooze60:"))
async def cb_snooze60(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = shift_task_deadline(task_id=task_id, minutes=60)
    if not updated:
        await callback.answer("Не найдено", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            f"⏰ Перенесено на +1 час:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("+1 час")


@router.callback_query(F.data.startswith("task:tmrw10:"))
async def cb_tmrw10(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    updated = shift_task_deadline(task_id=task_id, tomorrow_10=True)
    if not updated:
        await callback.answer("Не найдено", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            f"📅 Перенесено на завтра 10:00:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("Завтра 10:00")


@router.callback_query(F.data.startswith("task:edit_title:"))
async def cb_edit_title(callback: CallbackQuery, state: FSMContext) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    task = get_task(task_id=task_id, username=_owner(callback))
    if not task:
        await callback.answer("Задача не найдена", show_alert=True)
        return
    await state.set_state(TaskFlowStates.editing_title)
    await state.update_data(edit_task_id=task_id)
    if callback.message:
        await callback.message.answer(
            f"Введите новое название для задачи <b>#{task_id}</b>:",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
    await callback.answer()


@router.message(TaskFlowStates.editing_title)
async def on_edit_title(message: Message, state: FSMContext) -> None:
    new_title = (message.text or "").strip()
    if not new_title:
        await message.answer("Название не должно быть пустым:")
        return
    data = await state.get_data()
    task_id = data["edit_task_id"]
    updated = update_task(task_id=task_id, title=new_title, username=_owner(message))
    await state.clear()
    if updated:
        await message.answer(
            f"✏️ Обновлено:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
    else:
        await message.answer("Задача не найдена.", reply_markup=main_menu_keyboard())


@router.callback_query(F.data.startswith("task:edit_prio:"))
async def cb_edit_prio(callback: CallbackQuery, state: FSMContext) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    task = get_task(task_id=task_id, username=_owner(callback))
    if not task:
        await callback.answer("Задача не найдена", show_alert=True)
        return
    await state.set_state(TaskFlowStates.editing_priority)
    await state.update_data(edit_task_id=task_id)
    if callback.message:
        await callback.message.answer(
            f"Выберите новый приоритет для <b>#{task_id}</b>:",
            parse_mode="HTML",
            reply_markup=priority_keyboard(prefix="editprio"),
        )
    await callback.answer()


@router.callback_query(TaskFlowStates.editing_priority, F.data.startswith("editprio:"))
async def on_edit_prio(callback: CallbackQuery, state: FSMContext) -> None:
    prio = callback.data.split(":", 1)[1]
    data = await state.get_data()
    task_id = data["edit_task_id"]
    updated = update_task(task_id=task_id, priority=prio, username=_owner(callback))
    await state.clear()
    if callback.message and updated:
        await callback.message.edit_text(
            f"🎯 Приоритет обновлён:\n{_format_task_card(updated)}",
            parse_mode="HTML",
            reply_markup=active_task_keyboard(updated["id"]),
        )
    await callback.answer("Обновлено")


@router.callback_query(F.data.startswith("task:ask_del:"))
async def cb_ask_del(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    if callback.message:
        await callback.message.edit_text(
            f"Удалить задачу <b>#{task_id}</b>?",
            parse_mode="HTML",
            reply_markup=confirm_delete_keyboard(task_id),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("task:cancel_del:"))
async def cb_cancel_del(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    task = get_task(task_id=task_id, username=_owner(callback))
    if callback.message and task:
        kb = completed_task_keyboard(task_id) if task["completed"] else active_task_keyboard(task_id)
        await callback.message.edit_text(_format_task_card(task), parse_mode="HTML", reply_markup=kb)
    await callback.answer("Отменено")


@router.callback_query(F.data.startswith("task:del:"))
async def cb_del(callback: CallbackQuery) -> None:
    task_id = int(callback.data.split(":", 2)[2])
    deleted = delete_task(task_id=task_id, username=_owner(callback))
    if not deleted:
        await callback.answer("Уже удалено", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(f"🗑 Задача <b>#{task_id}</b> удалена.", parse_mode="HTML")
    await callback.answer("Удалено")


@router.message()
async def fallback_menu(message: Message) -> None:
    await message.answer("Используйте кнопки меню:", reply_markup=main_menu_keyboard())
