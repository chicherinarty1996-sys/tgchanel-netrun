"""Бизнес-логика: лимиты, подписки, стена спонсоров, атрибуция переходов."""
from __future__ import annotations

from datetime import datetime, timedelta

from aiogram import Bot

from config import settings
from db import connect

MEMBER_STATUSES = {"member", "administrator", "creator", "restricted"}


def day_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def get_or_create_user(conn, user_id: int, username: str | None = None, first_name: str | None = None):
    conn.execute(
        "INSERT OR IGNORE INTO users (id, username, first_name) VALUES (?, ?, ?)",
        (user_id, username, first_name),
    )
    conn.execute(
        "UPDATE users SET username = ?, first_name = ? WHERE id = ?",
        (username, first_name, user_id),
    )
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def log_event(conn, user_id: int | None, event_type: str, sponsor_id: int | None = None, payload: str | None = None) -> None:
    conn.execute(
        "INSERT INTO events (user_id, sponsor_id, type, payload) VALUES (?, ?, ?, ?)",
        (user_id, sponsor_id, event_type, payload),
    )


def has_access(conn, user_id: int) -> bool:
    row = conn.execute("SELECT unlocked_until FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row or not row["unlocked_until"]:
        return False
    try:
        return datetime.now() < datetime.fromisoformat(row["unlocked_until"])
    except ValueError:
        return False


def register_request(conn, user_id: int) -> bool:
    """Списывает один бесплатный запрос. Возвращает False, если пора показать стену."""
    user = get_or_create_user(conn, user_id)
    today = day_key()
    if user["requests_day"] != today:
        conn.execute(
            "UPDATE users SET requests_day = ?, requests_used = 0 WHERE id = ?", (today, user_id)
        )
        used = 0
    else:
        used = user["requests_used"] or 0

    if has_access(conn, user_id):
        log_event(conn, user_id, "request")
        return True
    if used >= settings.daily_free_limit:
        return False

    conn.execute(
        "UPDATE users SET requests_day = ?, requests_used = requests_used + 1 WHERE id = ?",
        (today, user_id),
    )
    log_event(conn, user_id, "request")
    return True


async def check_member(bot: Bot, chat_id: str, user_id: int) -> bool:
    """Проверка подписки через getChatMember (бот должен быть админом канала)."""
    try:
        member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
        return member.status in MEMBER_STATUSES
    except Exception:
        return False


async def verify_own_channel(bot: Bot, user_id: int) -> bool:
    if not settings.channel_chat_id:
        return False
    return await check_member(bot, settings.channel_chat_id, user_id)


async def verify_sponsor(bot: Bot, sponsor_row, user_id: int) -> bool | None:
    """True/False если бот админ; None если нужно подтверждение пересланным постом."""
    if sponsor_row["bot_is_admin"]:
        return await check_member(bot, sponsor_row["chat_id"], user_id)
    return None


def get_active_sponsors(conn, user_id: int, limit: int | None = None):
    """Ротация: сначала те, что не показывались недавно, затем по бюджету."""
    limit = limit or settings.max_sponsors
    return conn.execute(
        """
        SELECT s.*, c.chat_id, c.username AS channel_username, c.title, c.invite_link,
               c.bot_is_admin AS bot_is_admin
        FROM sponsors s
        JOIN channels c ON c.id = s.channel_id
        WHERE s.status = 'active' AND s.delivered < s.cap
        ORDER BY
          (SELECT COUNT(*) FROM events e
             WHERE e.sponsor_id = s.id AND e.user_id = ?
               AND e.type = 'unlock'
               AND e.ts >= datetime('now', ?)) ASC,
          s.budget_rub DESC,
          (s.cap - s.delivered) DESC
        LIMIT ?
        """,
        (user_id, f"-{settings.sponsor_cooldown_days} days", limit),
    ).fetchall()


def grant_unlock(conn, user_id: int, sponsor_ids: list[int]) -> None:
    until = (datetime.now() + timedelta(days=settings.unlock_days)).isoformat()
    conn.execute("UPDATE users SET unlocked_until = ? WHERE id = ?", (until, user_id))
    for sponsor_id in sponsor_ids:
        conn.execute("UPDATE sponsors SET delivered = delivered + 1 WHERE id = ?", (sponsor_id,))
        log_event(conn, user_id, "unlock", sponsor_id)
    log_event(conn, user_id, "gate_unlocked", payload=",".join(str(x) for x in sponsor_ids))


def set_deeplink_ref(conn, user_id: int, sponsor_id: int) -> None:
    conn.execute("UPDATE users SET ref_sponsor_id = ? WHERE id = ?", (sponsor_id, user_id))
    log_event(conn, user_id, "deeplink", sponsor_id, str(sponsor_id))


async def create_invite_link(bot: Bot, chat_id: str, name: str) -> str | None:
    """Персональная ссылка-приглашение, чтобы считать вступления по спонсору."""
    try:
        link = await bot.create_chat_invite_link(chat_id=chat_id, name=name[:64])
        return link.invite_link
    except Exception:
        return None


def forwarded_chat(message) -> tuple[int | None, str | None]:
    """Достаём канал из пересланного сообщения (fallback для спонсоров без прав бота)."""
    origin = getattr(message, "forward_origin", None)
    chat = getattr(origin, "chat", None)
    if chat is None:
        return None, None
    username = getattr(chat, "username", None)
    return getattr(chat, "id", None), username.lower() if username else None


def record_ref_click(conn, user_id: int, ref_type: str) -> None:
    """Записать переход по реферальной ссылке (deep link ?start=ref_*)."""
    conn.execute(
        "INSERT OR IGNORE INTO ref_clicks (user_id, ref_type) VALUES (?, ?)",
        (user_id, ref_type),
    )
    log_event(conn, user_id, "ref_click", payload=ref_type)


def has_ref_click(conn, user_id: int, ref_type: str) -> bool:
    """Проверить, переходил ли пользователь по реферальной ссылке."""
    row = conn.execute(
        "SELECT 1 FROM ref_clicks WHERE user_id = ? AND ref_type = ? LIMIT 1",
        (user_id, ref_type),
    ).fetchone()
    return row is not None


async def verify_our_bot(bot: Bot, user_id: int) -> bool:
    """Проверка подписки на бота-шаблон @AiHuUbTGbot через getChatMember."""
    return await check_member(bot, "@AiHuUbTGbot", user_id)
