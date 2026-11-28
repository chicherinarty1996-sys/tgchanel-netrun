"""Клавиатуры бота."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔧 Подобрать инструмент"), KeyboardButton(text="💡 Промпт дня")],
            [KeyboardButton(text="✂️ Сократить текст"), KeyboardButton(text="📋 Мои подборки")],
            [KeyboardButton(text="ℹ️ Как получить полный доступ"), KeyboardButton(text="🤝 Наши партнёры")],
        ],
        resize_keyboard=True,
    )


def tool_categories(categories: list[str]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=c, callback_data=f"cat:{c}")] for c in categories]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def tools_list(tools: list[dict], back: bool = True) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=t["name"], url=t["url"])] for t in tools]
    if back:
        rows.append([InlineKeyboardButton(text="← Другие категории", callback_data="cat:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def prompt_button(index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Ещё промпт →", callback_data=f"prompt:{index}")]]
    )


def gate_keyboard(own_link: str | None, sponsors) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if own_link:
        rows.append([InlineKeyboardButton(text="📢 Подписаться на канал", url=own_link)])
    for s in sponsors:
        url = s["invite_link"]
        if not url:
            username = s["channel_username"]
            url = f"https://t.me/{username}" if username else None
        title = s["title"] or s["channel_username"] or s["chat_id"]
        if url:
            rows.append([InlineKeyboardButton(text=f"➕ {title}", url=url)])
    rows.append([InlineKeyboardButton(text="✅ Проверить подписки", callback_data="check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def gate_keyboard_with_refs(buttons: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    """Клавиатура с произвольными кнопками-ссылками и кнопкой проверки."""
    rows = [[InlineKeyboardButton(text=text, url=url)] for text, url in buttons[:-1]]
    label, callback = buttons[-1]
    rows.append([InlineKeyboardButton(text=label, callback_data=callback)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ad_decision(ad_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Одобрить", callback_data=f"ad:approve:{ad_id}"),
                InlineKeyboardButton(text="Отклонить", callback_data=f"ad:reject:{ad_id}"),
            ]
        ]
    )
