"""Конфигурация проекта. Все значения читаются из окружения / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    autopost_bot_token: str = os.getenv("AUTOPOST_BOT_TOKEN", "")
    channel_chat_id: str = os.getenv("CHANNEL_CHAT_ID", "")
    draft_chat_id: str = os.getenv("DRAFT_CHAT_ID", "")
    admin_ids: tuple[int, ...] = tuple(
        int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
    )
    db_path: str = os.getenv("DB_PATH", "data/tgchanel.db")
    drafts_path: str = os.getenv("DRAFTS_PATH", "data/drafts.jsonl")
    daily_free_limit: int = _int("DAILY_FREE_LIMIT", 3)
    unlock_days: int = _int("UNLOCK_DAYS", 30)
    max_sponsors: int = _int("MAX_SPONSORS", 2)
    sponsor_cooldown_days: int = _int("SPONSOR_COOLDOWN_DAYS", 7)
    autopublish_after: str = os.getenv("AUTOPUBLISH_AFTER", "").strip()
    max_posts_per_run: int = _int("MAX_POSTS_PER_RUN", 4)
    price_per_unlock: float = _float("PRICE_PER_UNLOCK", 30.0)
    llm_api_url: str = os.getenv("LLM_API_URL", "").strip()
    llm_api_key: str = os.getenv("LLM_API_KEY", "").strip()
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_url and self.llm_api_key)


settings = Settings()
