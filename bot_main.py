"""Точка входа телеграм-бота: python bot_main.py"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from bot_handlers import router
from config import settings
from db import connect, init_db


async def register_own_channel(bot: Bot) -> None:
    if not settings.channel_chat_id:
        return
    username = None
    title = None
    try:
        chat = await bot.get_chat(settings.channel_chat_id)
        username = chat.username
        title = chat.title
    except Exception as exc:  # канал ещё не создан или бот не админ
        logging.warning("Не удалось получить данные канала: %s", exc)
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO channels (chat_id, username, title, type, bot_is_admin) "
            "VALUES (?, ?, ?, 'own', 1)",
            (settings.channel_chat_id, username, title),
        )


async def main() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not settings.bot_token:
        raise RuntimeError("Заполните BOT_TOKEN в .env (см. .env.example)")

    init_db()
    bot = Bot(token=settings.bot_token)
    await register_own_channel(bot)

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    logging.info("Бот запущен. Канал: %s", settings.channel_chat_id or "не задан")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
