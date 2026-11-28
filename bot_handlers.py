"""Хендлеры бота: инструменты, промпты, стена подписок и админка рекламодателей."""
from __future__ import annotations

import json
import re
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot_keyboards import (
    ad_decision,
    gate_keyboard,
    main_menu,
    prompt_button,
    tool_categories,
    tools_list,
)
from config import settings
from db import connect
from services import (
    check_member,
    create_invite_link,
    forwarded_chat,
    get_active_sponsors,
    get_or_create_user,
    grant_unlock,
    has_ref_click,
    log_event,
    record_ref_click,
    set_deeplink_ref,
    verify_our_bot,
    verify_own_channel,
    verify_sponsor,
)

router = Router()
CONTENT = Path(__file__).parent
TOOLS = json.loads((CONTENT / "tools.json").read_text(encoding="utf-8"))
PROMPTS = json.loads((CONTENT / "prompts.json").read_text(encoding="utf-8"))


class AdNew(StatesGroup):
    link = State()
    budget = State()
    cap = State()
    creative = State()


class WaitText(StatesGroup):
    text = State()


class VerifyForward(StatesGroup):
    wait = State()


def is_admin(user_id: int) -> bool:
    return not settings.admin_ids or user_id in settings.admin_ids


async def respond(target, text: str, **kwargs) -> None:
    if isinstance(target, CallbackQuery):
        await target.message.answer(text, **kwargs)
    else:
        await target.answer(text, **kwargs)


def own_channel_link(conn) -> str | None:
    row = conn.execute(
        "SELECT chat_id, username, invite_link FROM channels WHERE type = 'own' LIMIT 1"
    ).fetchone()
    if not row:
        return None
    if row["invite_link"]:
        return row["invite_link"]
    username = row["username"] or (
        row["chat_id"].lstrip("@") if row["chat_id"].startswith("@") else None
    )
    return f"https://t.me/{username}" if username else None


async def show_gate(target, bot: Bot, user_id: int) -> None:
    """Показываем все каналы, на которые нужно подписаться."""
    with connect() as conn:
        sponsors = get_active_sponsors(conn, user_id, limit=100)
        link = own_channel_link(conn)
        log_event(conn, user_id, "gate_shown")
        for sponsor in sponsors:
            log_event(conn, user_id, "gate_shown", sponsor["id"])

    # Кнопки с deep-link рефералами для каналов, которые мы не можем проверить автоматически
    from bot_keyboards import gate_keyboard_with_refs

    ref_buttons = [
        ("fichi_ai", "FICHI.AI — 200+ нейросетей без VPN"),
        ("speshu", "СПЕШУ АИ: Проводники в ИИ"),
        ("chadgpt_ru", "Chad AI — нейросети без VPN"),
    ]
    buttons = []
    if link:
        buttons.append(("📢 Подписаться на канал «ИИ по делу»", link))
    for ref_type, title in ref_buttons:
        buttons.append((f"➕ {title}", f"https://t.me/iipodelu_bot?start=ref_{ref_type}"))
    buttons.append(("🤖 Перейти в бота @AiHuUbTGbot и нажать /start", "https://t.me/AiHuUbTGbot"))
    buttons.append(("✅ Проверить подписки", "check"))

    text = (
        "🔒 Доступ к боту открывается после подписки на каналы партнёров.\n\n"
        "1) подпишитесь на канал «ИИ по делу»;\n"
        "2) перейдите по ссылкам на каналы партнёров ниже (это реклама);\n"
        "3) нажмите «/start» у бота @AiHuUbTGbot;\n"
        "4) нажмите «Проверить подписки».\n\n"
        "Доступ откроется сразу после подтверждения всех переходов и подписки на бота."
    )
    await respond(target, text, reply_markup=gate_keyboard_with_refs(buttons))


async def check_all_subscriptions(
    bot: Bot, user_id: int
) -> tuple[bool, list, list, list, list, list]:
    """Проверяет: канал, бота @AiHuUbTGbot и переходы по реф-ссылкам партнёров."""
    with connect() as conn:
        sponsors = get_active_sponsors(conn, user_id, limit=100)
    own_ok = await verify_own_channel(bot, user_id)
    our_bot_ok = await verify_our_bot(bot, user_id)

    confirmed: list[int] = []
    missing: list[str] = []
    need_forward = []
    ref_ok = True
    ref_missing: list[str] = []

    for sponsor in sponsors:
        username = sponsor["channel_username"] or ""
        ref_type = f"ref_{username}"
        title = sponsor["title"] or sponsor["channel_username"] or sponsor["chat_id"]
        result = await verify_sponsor(bot, sponsor, user_id)

        # Если бот админ канала — проверяем подписку реально
        if result is True:
            confirmed.append(sponsor["id"])
        elif result is None:
            # Не можем проверить автоматически — ждём реферальный переход
            with connect() as conn:
                clicked = has_ref_click(conn, user_id, ref_type)
            if clicked:
                confirmed.append(sponsor["id"])
            else:
                ref_missing.append(title)
                ref_ok = False
        else:
            missing.append(title)

    all_ok = own_ok and our_bot_ok and ref_ok and not missing and not need_forward and not ref_missing
    return all_ok, sponsors, confirmed, missing, need_forward, ref_missing


async def ensure_access(target, bot: Bot, user_id: int) -> bool:
    """Доступ к боту только после подписки на все каналы (рекламная стена)."""
    if is_admin(user_id):  # владелец не блокируется
        return True
    ok, _, _, _, _, _ = await check_all_subscriptions(bot, user_id)
    if ok:
        with connect() as conn:
            grant_unlock(conn, user_id, [])
        return True
    await show_gate(target, bot, user_id)
    return False


def extractive_summary(text: str, max_chars: int = 600) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    result = ""
    for sentence in sentences[:3]:
        if len(result) + len(sentence) > max_chars:
            break
        result += sentence + " "
    return result.strip() or text.strip()[:max_chars]


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
    args = (command.args or "").strip()
    with connect() as conn:
        get_or_create_user(conn, message.from_user.id, message.from_user.username, message.from_user.first_name)
        if args.startswith("ad_") and args[3:].isdigit():
            set_deeplink_ref(conn, message.from_user.id, int(args[3:]))
        elif args.startswith("ref_") and args[4:]:
            # Пользователь пришёл по рекламной ссылке партнёра — фиксируем переход
            ref_type = "ref_" + re.sub(r"[^A-Za-z0-9_]", "", args[4:])
            record_ref_click(conn, message.from_user.id, ref_type)
            log_event(conn, message.from_user.id, "ref_start", payload=ref_type)
    if not await ensure_access(message, bot, message.from_user.id):
        return
    await message.answer(
        "«ИИ по делу» — практические инструменты и готовые промпты каждый день.\n\n"
        "Доступ открыт. Выберите действие:",
        reply_markup=main_menu(),
    )


@router.message(F.text == "ℹ️ Как получить полный доступ")
async def how_to(message: Message, bot: Bot) -> None:
    await show_gate(message, bot, message.from_user.id)


@router.message(F.text == "🤝 Наши партнёры")
async def partners(message: Message) -> None:
    with connect() as conn:
        sponsors = get_active_sponsors(conn, message.from_user.id, limit=100)
        own_link = own_channel_link(conn)
    lines = ["Рекламные партнёры проекта (подписка добровольная):", ""]
    if own_link:
        lines.append(f"• Канал «ИИ по делу» — {own_link}")
    for s in sponsors:
        url = s["invite_link"] or (
            f"https://t.me/{s['channel_username']}" if s["channel_username"] else None
        )
        title = s["title"] or s["channel_username"] or s["chat_id"]
        lines.append(f"• {title} — {url}" if url else f"• {title}")
    await message.answer("\n".join(lines))


@router.message(F.text == "🔧 Подобрать инструмент")
async def choose_category(message: Message, bot: Bot) -> None:
    if not await ensure_access(message, bot, message.from_user.id):
        return
    categories = sorted({t["category"] for t in TOOLS})
    await message.answer("Какая задача?", reply_markup=tool_categories(categories))


@router.callback_query(F.data == "cat:back")
async def back_to_categories(callback: CallbackQuery) -> None:
    categories = sorted({t["category"] for t in TOOLS})
    await callback.message.edit_text("Какая задача?", reply_markup=tool_categories(categories))
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def show_tools(callback: CallbackQuery) -> None:
    category = callback.data.split(":", 1)[1]
    if category == "back":
        return
    items = [t for t in TOOLS if t["category"] == category]
    text = f"*{category}*\n\n" + "\n".join(f"• {t['name']} — {t['description']}" for t in items)
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=tools_list(items))
    await callback.answer()


@router.message(F.text == "💡 Промпт дня")
async def prompt_of_day(message: Message, bot: Bot) -> None:
    if not await ensure_access(message, bot, message.from_user.id):
        return
    index = 0
    prompt = PROMPTS[index]
    await message.answer(
        f"*{prompt['title']}*\n\n`{prompt['text']}`",
        parse_mode="Markdown",
        reply_markup=prompt_button(index),
    )


@router.callback_query(F.data.startswith("prompt:"))
async def next_prompt(callback: CallbackQuery, bot: Bot) -> None:
    if not await ensure_access(callback, bot, callback.from_user.id):
        await callback.answer()
        return
    index = (int(callback.data.split(":", 1)[1]) + 1) % len(PROMPTS)
    prompt = PROMPTS[index]
    await callback.message.edit_text(
        f"*{prompt['title']}*\n\n`{prompt['text']}`",
        parse_mode="Markdown",
        reply_markup=prompt_button(index),
    )
    await callback.answer()


@router.message(F.text == "✂️ Сократить текст")
async def ask_text(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await ensure_access(message, bot, message.from_user.id):
        return
    await state.set_state(WaitText.text)
    await message.answer("Пришлите текст — сделаю короткую выжимку.")


@router.message(WaitText.text)
async def shorten_text(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not message.text:
        await message.answer("Нужен текстовый сообщение.")
        return
    await message.answer("Выжимка:\n\n" + extractive_summary(message.text))


@router.message(F.text == "📋 Мои подборки")
async def my_picks(message: Message, bot: Bot) -> None:
    if not await ensure_access(message, bot, message.from_user.id):
        return
    categories = sorted({t["category"] for t in TOOLS})
    text = "Подборки по задачам:\n\n" + "\n".join(f"• {c}" for c in categories)
    await message.answer(text, reply_markup=tool_categories(categories))


@router.callback_query(F.data == "check")
async def check_subscriptions(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    user_id = callback.from_user.id
    ok, sponsors, confirmed, missing, need_forward, ref_missing = await check_all_subscriptions(bot, user_id)
    if ok:
        with connect() as conn:
            grant_unlock(conn, user_id, confirmed)
            log_event(conn, user_id, "verify_ok", payload=",".join(map(str, confirmed)))
        await callback.message.edit_text("Готово! Доступ открыт. Выберите действие 👇", reply_markup=main_menu())
        await callback.answer("Подписки подтверждены")
        return

    own_ok = await verify_own_channel(bot, user_id)
    our_bot_ok = await verify_our_bot(bot, user_id)
    lines = []
    if not own_ok:
        lines.append("• подпишитесь на «ИИ по делу»")
    if not our_bot_ok:
        lines.append("• нажмите /start у бота @AiHuUbTGbot")
    lines += [f"• подпишитесь на канал-партнёр: {title}" for title in missing]
    lines += [f"• перейдите по рекламной ссылке: {title}" for title in ref_missing]
    if need_forward:
        await state.set_state(VerifyForward.wait)
        await state.update_data(
            sponsor_ids=[s["id"] for s in need_forward],
            confirmed=confirmed,
            own_ok=own_ok,
        )
        lines += [
            f"• перешлите пост из канала «{s['title'] or s['channel_username']}» боту"
            for s in need_forward
        ]
    await callback.message.edit_text("Осталось:\n" + "\n".join(lines) + "\n\nПроверьте ещё раз кнопкой ниже.")
    await callback.answer("Проверка выполнена")


@router.message(VerifyForward.wait, F.forward_origin)
async def confirm_forward(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    chat_id, username = forwarded_chat(message)
    with connect() as conn:
        placeholders = ",".join("?" for _ in data["sponsor_ids"])
        rows = conn.execute(
            f"SELECT s.id, c.chat_id, c.username FROM sponsors s "
            f"JOIN channels c ON c.id = s.channel_id WHERE s.id IN ({placeholders})",
            tuple(data["sponsor_ids"]),
        ).fetchall()
        confirmed = list(data["confirmed"])
        for row in rows:
            same_id = chat_id is not None and str(row["chat_id"]).lstrip("-") == str(chat_id).lstrip("-")
            same_name = bool(username and row["username"] and row["username"].lower() == username)
            if same_id or same_name:
                if row["id"] not in confirmed:
                    confirmed.append(row["id"])
                log_event(conn, message.from_user.id, "forward_confirm", row["id"])

        own_ok = data["own_ok"] or await verify_own_channel(bot, message.from_user.id)
        remaining = [sid for sid in data["sponsor_ids"] if sid not in confirmed]
        if own_ok and not remaining:
            grant_unlock(conn, message.from_user.id, confirmed)
            await state.clear()
            await message.answer("Готово! Полный доступ открыт на 30 дней.", reply_markup=main_menu())
        else:
            await state.update_data(confirmed=confirmed, sponsor_ids=remaining, own_ok=own_ok)
            await message.answer("Канал принят. Перешлите пост ещё из одного канала, если он остался в списке.")


@router.message(VerifyForward.wait)
async def forward_hint(message: Message) -> None:
    await message.answer("Нужно переслать сообщение именно из канала-партнёра, а не написать текст.")


def parse_channel_link(raw: str) -> tuple[str, str | None]:
    raw = raw.strip()
    if raw.startswith("@"):
        return raw, raw[1:]
    match = re.search(r"t\.me/([A-Za-z0-9_]+)", raw)
    if match:
        return "@" + match.group(1), match.group(1)
    if re.fullmatch(r"-?\d+", raw):
        return raw, None
    return raw, None


@router.message(Command("ad_new"))
async def ad_new(message: Message, state: FSMContext) -> None:
    if not is_admin(message.from_user.id):
        return
    await state.set_state(AdNew.link)
    await message.answer("Пришлите ссылку на канал-партнёра (@username, t.me/... или -100...).")


@router.message(AdNew.link)
async def ad_link(message: Message, state: FSMContext) -> None:
    chat_id, username = parse_channel_link(message.text or "")
    await state.update_data(chat_id=chat_id, username=username)
    await state.set_state(AdNew.budget)
    await message.answer("Бюджет в рублях (цифрой):")


@router.message(AdNew.budget)
async def ad_budget(message: Message, state: FSMContext) -> None:
    try:
        budget = float((message.text or "").replace(",", "."))
    except ValueError:
        await message.answer("Нужно число, например 5000")
        return
    await state.update_data(budget=budget)
    await state.set_state(AdNew.cap)
    await message.answer("Сколько подписок/разблокировок оплачиваем (цифрой):")


@router.message(AdNew.cap)
async def ad_cap(message: Message, state: FSMContext) -> None:
    if not (message.text or "").isdigit():
        await message.answer("Нужно целое число, например 100")
        return
    await state.update_data(cap=int(message.text))
    await state.set_state(AdNew.creative)
    await message.answer("Текст объявления / что рекламируем:")


@router.message(AdNew.creative)
async def ad_creative(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    await state.clear()
    me = await bot.get_me()
    bot_is_admin = await check_member(bot, data["chat_id"], me.id)
    invite = await create_invite_link(bot, data["chat_id"], "Реклама ИИ по делу") if bot_is_admin else None
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO channels (chat_id, username, title, type, bot_is_admin, invite_link) "
            "VALUES (?, ?, ?, 'sponsor', ?, ?)",
            (data["chat_id"], data["username"], data["username"] or data["chat_id"], int(bot_is_admin), invite),
        )
        channel = conn.execute("SELECT id FROM channels WHERE chat_id = ?", (data["chat_id"],)).fetchone()
        cur = conn.execute(
            "INSERT INTO sponsors (channel_id, owner_id, budget_rub, cap, price_per_unlock, creative, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (
                channel["id"],
                message.from_user.id,
                data["budget"],
                data["cap"],
                settings.price_per_unlock,
                message.text,
            ),
        )
        ad_id = cur.lastrowid
    await message.answer(
        f"Заявка №{ad_id} создана.\nКанал: {data['chat_id']}\nБюджет: {data['budget']} ₽\n"
        f"Лимит: {data['cap']}\nПроверка ботом: {'да' if bot_is_admin else 'нет (нужен пересыл поста)'}\n\n"
        f"Цена за разблокировку: {settings.price_per_unlock} ₽",
        reply_markup=ad_decision(ad_id),
    )


@router.callback_query(F.data.startswith("ad:"))
async def ad_decision_handler(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав", show_alert=True)
        return
    _, action, raw_id = callback.data.split(":")
    ad_id = int(raw_id)
    status = {"approve": "active", "reject": "paused"}.get(action, "paused")
    with connect() as conn:
        conn.execute("UPDATE sponsors SET status = ? WHERE id = ?", (status, ad_id))
    await callback.message.edit_text(f"Заявка №{ad_id}: {status}")
    await callback.answer()


@router.message(Command("ad_list"))
async def ad_list(message: Message) -> None:
    if not is_admin(message.from_user.id):
        return
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.id, c.chat_id, s.status, s.delivered, s.cap, s.budget_rub "
            "FROM sponsors s JOIN channels c ON c.id = s.channel_id ORDER BY s.id"
        ).fetchall()
    if not rows:
        await message.answer("Рекламодателей пока нет. Добавьте: /ad_new")
        return
    text = "\n".join(
        f"#{r['id']} {r['chat_id']} — {r['status']}, {r['delivered']}/{r['cap']}, {r['budget_rub']} ₽"
        for r in rows
    )
    await message.answer(text)


@router.message(Command("ad_stats"))
async def ad_stats(message: Message) -> None:
    if not is_admin(message.from_user.id):
        return
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.id, c.chat_id, "
            "SUM(CASE WHEN e.type='gate_shown' THEN 1 ELSE 0 END) AS shows, "
            "SUM(CASE WHEN e.type='unlock' THEN 1 ELSE 0 END) AS unlocks "
            "FROM sponsors s JOIN channels c ON c.id = s.channel_id "
            "LEFT JOIN events e ON e.sponsor_id = s.id GROUP BY s.id ORDER BY s.id"
        ).fetchall()
    if not rows:
        await message.answer("Статистики пока нет.")
        return
    text = "\n".join(
        f"#{r['id']} {r['chat_id']}: показов в стене {r['shows'] or 0}, разблокировок {r['unlocks'] or 0}"
        for r in rows
    )
    await message.answer(text)


@router.message(Command("help"))
async def help_cmd(message: Message) -> None:
    await message.answer(
        "Доступ открывается после подписки на канал «ИИ по делу» и ВСЕ каналы партнёров.\n\n"
        "Команды:\n"
        "/start — главное меню и проверка подписок\n"
        "/help — эта справка\n"
        "/ad_new — добавить рекламодателя (админ)\n"
        "/ad_list — список рекламодателей (админ)\n"
        "/ad_stats — статистика по спонсорам (админ)"
    )


@router.message(F.text)
async def fallback(message: Message) -> None:
    await message.answer("Выберите действие в меню 👇", reply_markup=main_menu())
