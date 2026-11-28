"""Точка входа: выбор бота через BOT_MODE (user/auto)."""
import asyncio
import os

from bot_main import main as user_main
from autopost_bot_main import main as auto_main


async def run() -> None:
    if os.getenv("BOT_MODE", "user").lower() == "auto":
        await auto_main()
    else:
        await user_main()


if __name__ == "__main__":
    asyncio.run(run())
