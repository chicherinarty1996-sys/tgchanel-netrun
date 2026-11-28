"""Точка входа для InjectCloud: запускает оба бота в одном контейнере."""
import asyncio

from bot_main import main as user_main
from autopost_bot_main import main as auto_main


async def run() -> None:
        await asyncio.gather(user_main(), auto_main())


if __name__ == "__main__":
        asyncio.run(run())
    
