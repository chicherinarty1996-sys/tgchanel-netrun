"""Хендлеры служебного бота автопоста (только для владельца)."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from worker import _read_drafts, publish_one, remove_draft
from config import settings
from db import connect

router = Router()


def is_owner(user_id: int) -> bool:
    return not settings.admin_ids or user_id in settings.admin_ids


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    if not is_owner(message.from_user.id):
        await message.answer("Это служебный бот только для владельца канала.")
        return
    await message.answer(
        "Бот автопоста.\n\n"
        "Команды:\n"
        "/queue — что в очереди черновиков\n"
        "/publish_all — опубликовать всю очередь\n"
        "/status — статистика постов\n\n"
        "Новые черновики приходят сюда с кнопками «Опубликовать» и «Отклонить»."
    )


@router.message(Command("queue"))
async def queue_cmd(message: Message) -> None:
    if not is_owner(message.from_user.id):
        return
    drafts = _read_drafts()
    if not drafts:
        await message.answer("Очередь пуста.")
        return
    text = "\n\n".join(f"• {d['text'][:180]}…" for d in drafts)
    await message.answer(f"В очереди {len(drafts)}:\n\n{text}")


@router.message(Command("publish_all"))
async def publish_all_cmd(message: Message, bot: Bot) -> None:
    if not is_owner(message.from_user.id):
        return
    drafts = _read_drafts()
    if not drafts:
        await message.answer("Очередь пуста.")
        return
    for draft in drafts:
        await publish_one(bot, draft)
    from autoposter.worker import _write_drafts

    _write_drafts([])
    await message.answer(f"Опубликовано: {len(drafts)}")


@router.message(Command("status"))
async def status_cmd(message: Message) -> None:
    if not is_owner(message.from_user.id):
        return
    with connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM published_posts GROUP BY status"
        ).fetchall()
    await message.answer("\n".join(f"{r['status']}: {r['c']}" for r in rows) or "Пусто")


@router.callback_query(F.data.startswith("pub:"))
async def approve(callback: CallbackQuery, bot: Bot) -> None:
    if not is_owner(callback.from_user.id):
        await callback.answer("Недостаточно прав", show_alert=True)
        return
    digest = callback.data.split(":", 1)[1]
    record = next((r for r in _read_drafts() if r["hash"] == digest), None)
    if not record:
        await callback.message.edit_text("Черновик уже обработан.")
        await callback.answer()
        return
    await publish_one(bot, record)
    remove_draft(digest)
    await callback.message.edit_text("✅ Опубликовано в канале.")
    await callback.answer("Опубликовано")


@router.callback_query(F.data.startswith("disc:"))
async def discard(callback: CallbackQuery) -> None:
    if not is_owner(callback.from_user.id):
        await callback.answer("Недостаточно прав", show_alert=True)
        return
    digest = callback.data.split(":", 1)[1]
    remove_draft(digest)
    with connect() as conn:
        conn.execute("UPDATE published_posts SET status = 'discarded' WHERE content_hash = ?", (digest,))
    await callback.message.edit_text("❌ Черновик отклонён.")
    await callback.answer("Отклонено")
