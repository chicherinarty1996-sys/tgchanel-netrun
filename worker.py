"""Запуск автопоста: python -m autoposter.worker --once"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path

import httpx
from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from pipeline import (
    content_hash,
    dedupe,
    is_allowed,
    normalize_url,
    render_post,
    summarize,
    translate_to_russian,
)
from sources import collect, get_image
from config import settings
from db import connect, init_db

log = logging.getLogger("autoposter")


def autopublish_due() -> bool:
    """До AUTOPUBLISH_AFTER посты уходят в черновики на подтверждение."""
    if not settings.autopublish_after:
        return False
    try:
        return datetime.now() >= datetime.fromisoformat(settings.autopublish_after)
    except ValueError:
        log.warning("Неверный формат AUTOPUBLISH_AFTER, используем черновики")
        return False


def source_markup(url: str) -> InlineKeyboardMarkup:
    """Ссылка спрятана под кнопкой, а не растягивает пост."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Источник ↗️", url=url)]]
    )


async def send_photo_safe(bot: Bot, chat_id, image: str, caption: str, reply_markup=None):
    """Скачиваем картинку и отдаём файлом — Telegram не зависит от хоста источника."""
    try:
        async with httpx.AsyncClient(
            timeout=15, follow_redirects=True, headers={"User-Agent": "IIPoDeluBot/1.0"}
        ) as client:
            response = await client.get(image)
            response.raise_for_status()
            content = response.content
        if not content or len(content) > 8_000_000:
            return None
        return await bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(content, filename="cover.jpg"),
            caption=caption,
            reply_markup=reply_markup,
        )
    except Exception as exc:
        log.warning("Не удалось отправить фото: %s", exc)
        return None


def _read_drafts() -> list[dict]:
    path = Path(settings.drafts_path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_drafts(records: list[dict]) -> None:
    path = Path(settings.drafts_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )


async def publish_one(bot: Bot, record: dict) -> None:
    """Публикует один одобренный черновик в канал (с картинкой, если есть)."""
    message = None
    image = record.get("image_url")
    if image and len(record["text"]) <= 1000:
        message = await send_photo_safe(
            bot, settings.channel_chat_id, image, record["text"], source_markup(record["url"])
        )
    if message is None:
        message = await bot.send_message(
            chat_id=settings.channel_chat_id,
            text=record["text"],
            reply_markup=source_markup(record["url"]),
            disable_web_page_preview=False,
        )
        if image:
            await send_photo_safe(bot, settings.channel_chat_id, image, "")
    with connect() as conn:
        conn.execute(
            "UPDATE published_posts SET status = 'published', target_message_id = ? WHERE content_hash = ?",
            (message.message_id, record["hash"]),
        )


def remove_draft(digest: str) -> None:
    _write_drafts([r for r in _read_drafts() if r["hash"] != digest])


async def send_for_approval(bot: Bot, record: dict) -> None:
    """Присылает черновик администратору с кнопками опубликовать/отклонить."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Опубликовать", callback_data=f"pub:{record['hash']}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"disc:{record['hash']}"),
            ],
            [InlineKeyboardButton(text="Источник ↗️", url=record["url"])],
        ]
    )
    caption = "ЧЕРНОВИК (на проверке):\n\n" + record["text"]
    image = record.get("image_url")
    for admin_id in settings.admin_ids:
        try:
            sent_photo = None
            if image and len(caption) <= 1000:
                sent_photo = await send_photo_safe(bot, admin_id, image, caption, markup)
            if sent_photo is None:
                await bot.send_message(chat_id=admin_id, text=caption, reply_markup=markup)
                if image:
                    await send_photo_safe(bot, admin_id, image, "")
        except Exception as exc:
            log.warning("Не удалось отправить черновик admin %s: %s", admin_id, exc)


async def run_once(bot: Bot) -> int:
    """Собирает новые материалы: в канал сразу или в очередь на подтверждение."""
    init_db()
    with connect() as conn:
        seen_urls = {row[0] for row in conn.execute("SELECT source_url FROM published_posts")}
        seen_hashes = {row[0] for row in conn.execute("SELECT content_hash FROM published_posts")}

    raw = await collect()
    fresh = dedupe([item for item in raw if is_allowed(item)], seen_urls, seen_hashes)
    log.info("Найдено %s новых материалов", len(fresh))

    drafts = _read_drafts()
    created = 0
    for item in fresh[: settings.max_posts_per_run]:
        digest = content_hash(item)
        title_ru = await translate_to_russian(item.title)
        summary_ru = await summarize(item)
        text = render_post(item, summary_ru, title=title_ru, source_name=item.source)
        url = normalize_url(item.url)
        image = await get_image(item.url)
        record = {"hash": digest, "url": url, "text": text, "image_url": image}

        if autopublish_due():
            await publish_one(bot, record)
            status, target_id = "published", None
        else:
            drafts.append(record)
            status, target_id = "draft", None
            await send_for_approval(bot, record)

        with connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO published_posts "
                "(source_url, content_hash, draft_message_id, target_message_id, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (url, digest, None, target_id, status),
            )
        created += 1
        await asyncio.sleep(1)

    if not autopublish_due():
        _write_drafts(drafts)
        log.info("В очередь черновиков: %s (файл %s)", created, settings.drafts_path)
    else:
        log.info("Опубликовано в канал: %s", created)
    return created


async def publish_pending(bot: Bot) -> int:
    """Публикует всю очередь черновиков без подтверждения."""
    if not settings.channel_chat_id:
        raise RuntimeError("Задайте CHANNEL_CHAT_ID в .env")
    pending = _read_drafts()
    for record in pending:
        await publish_one(bot, record)
    _write_drafts([])
    log.info("Из очереди опубликовано: %s", len(pending))
    return len(pending)


def autopost_bot() -> Bot:
    token = settings.autopost_bot_token or settings.bot_token
    if not token:
        raise RuntimeError("Заполните AUTOPOST_BOT_TOKEN в .env")
    return Bot(token=token)


async def once() -> int:
    bot = autopost_bot()
    try:
        return await run_once(bot)
    finally:
        await bot.session.close()


async def publish() -> int:
    bot = autopost_bot()
    try:
        return await publish_pending(bot)
    finally:
        await bot.session.close()


async def loop(interval_minutes: int) -> None:
    while True:
        count = await once()
        log.info("Обработано: %s. Следующий запуск через %s мин.", count, interval_minutes)
        await asyncio.sleep(interval_minutes * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="Автопост канала «ИИ по делу»")
    parser.add_argument("--once", action="store_true", help="один запуск (по умолчанию)")
    parser.add_argument("--publish", action="store_true", help="опубликовать очередь черновиков")
    parser.add_argument("--loop", action="store_true", help="постоянная работа")
    parser.add_argument("--interval", type=int, default=180, help="интервал в минутах для --loop")
    args = parser.parse_args()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not (settings.autopost_bot_token or settings.bot_token):
        raise RuntimeError("Заполните AUTOPOST_BOT_TOKEN в .env")
    if args.publish:
        asyncio.run(publish())
    elif args.loop:
        asyncio.run(loop(args.interval))
    else:
        asyncio.run(once())


if __name__ == "__main__":
    main()
