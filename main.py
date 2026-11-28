"""Точка входа для InjectCloud: выбирает бота по переменной BOT_MODE."""
import asyncio
import os

from bot_main import main as user_main
from autopost_bot_main import main as auto_main


async def run() -> None:
    mode = os.getenv("BOT_MODE", "user").lower()
    if mode == "auto":
        await auto_main()
    else:
        await user_main()


if __name__ == "__main__":
    asyncio.run(run())
