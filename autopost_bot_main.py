"""Точка входа служебного бота автопоста: python autopost_bot_main.py"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from autopost_bot_handlers import router
from config import settings
from db import init_db


async def main() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not settings.autopost_bot_token:
        raise RuntimeError("Заполните AUTOPOST_BOT_TOKEN в .env")
    init_db()
    bot = Bot(token=settings.autopost_bot_token)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    logging.info("Бот автопоста запущен")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
