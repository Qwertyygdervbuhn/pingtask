from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Создать задачу"), KeyboardButton(text="📋 Активные задачи")],
            [KeyboardButton(text="🔴 Важные (high)"), KeyboardButton(text="⏰ Просроченные")],
            [KeyboardButton(text="✅ Выполненные"), KeyboardButton(text="📊 Сводка")],
            [KeyboardButton(text="⚙️ Настройки"), KeyboardButton(text="🔗 Привязка TG")],
            [KeyboardButton(text="🧭 Главное меню")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие в меню...",
    )


def cancel_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="❌ Отменить ввод"), KeyboardButton(text="🧭 Главное меню")],
        ],
        resize_keyboard=True,
    )


def priority_keyboard(prefix: str = "newprio") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🟢 low", callback_data=f"{prefix}:low"),
                InlineKeyboardButton(text="🟡 normal", callback_data=f"{prefix}:normal"),
                InlineKeyboardButton(text="🔴 high", callback_data=f"{prefix}:high"),
            ],
            [
                InlineKeyboardButton(text="❌ Отмена", callback_data="newtask:cancel"),
            ],
        ]
    )


def deadline_presets_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⏱ +15 мин", callback_data="newdl:15m"),
                InlineKeyboardButton(text="⏱ +1 час", callback_data="newdl:1h"),
                InlineKeyboardButton(text="⏱ +3 часа", callback_data="newdl:3h"),
            ],
            [
                InlineKeyboardButton(text="📅 Завтра 10:00", callback_data="newdl:tomorrow10"),
                InlineKeyboardButton(text="✍️ Вручную", callback_data="newdl:manual"),
            ],
            [
                InlineKeyboardButton(text="❌ Отмена", callback_data="newtask:cancel"),
            ],
        ]
    )


def active_task_keyboard(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Готово", callback_data=f"task:done:{task_id}"),
                InlineKeyboardButton(text="✏️ Название", callback_data=f"task:edit_title:{task_id}"),
                InlineKeyboardButton(text="🎯 Приоритет", callback_data=f"task:edit_prio:{task_id}"),
            ],
            [
                InlineKeyboardButton(text="⏰ +30м", callback_data=f"task:snooze30:{task_id}"),
                InlineKeyboardButton(text="⏰ +1ч", callback_data=f"task:snooze60:{task_id}"),
                InlineKeyboardButton(text="📅 Завтра 10:00", callback_data=f"task:tmrw10:{task_id}"),
            ],
            [
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"task:ask_del:{task_id}"),
            ],
        ]
    )


def deadline_action_keyboard(task_id: int) -> InlineKeyboardMarkup:
    return active_task_keyboard(task_id)


def confirm_delete_keyboard(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"task:del:{task_id}"),
                InlineKeyboardButton(text="↩️ Отмена", callback_data=f"task:cancel_del:{task_id}"),
            ]
        ]
    )


def completed_task_keyboard(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="↩️ Вернуть в работу", callback_data=f"task:reopen:{task_id}"),
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"task:ask_del:{task_id}"),
            ]
        ]
    )


def settings_keyboard(quiet_enabled: bool) -> InlineKeyboardMarkup:
    toggle_text = "🔕 Выключить тихие часы" if quiet_enabled else "🔔 Включить тихие часы"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=toggle_text, callback_data="settings:quiet_toggle")],
            [
                InlineKeyboardButton(text="🌙 23:00–08:00", callback_data="settings:quiet_preset:23:00-08:00"),
                InlineKeyboardButton(text="🌙 00:00–07:00", callback_data="settings:quiet_preset:00:00-07:00"),
            ],
            [InlineKeyboardButton(text="✍️ Задать интервал", callback_data="settings:quiet_custom")],
            [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="settings:refresh")],
        ]
    )
