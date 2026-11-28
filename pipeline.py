"""Фильтры, дедупликация и генерация текста поста."""
from __future__ import annotations

import hashlib
import re

import httpx

from autoposter.sources import RawItem
from config import settings

BANNED_WORDS = (
    "казино", "ставк", "букмекер", "крипто-скам", "заработать миллион",
    "политика", "война", "здоровью", "лекарство", "диагноз",
)
HASHTAGS = "#ИИ #Нейросети #Инструменты"


def normalize_url(url: str) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()


def content_hash(item: RawItem) -> str:
    base = normalize_url(item.url) or (item.title + item.summary).lower()
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def is_allowed(item: RawItem) -> bool:
    haystack = (item.title + " " + item.summary).lower()
    return (
        len(item.title.strip()) >= 10
        and item.url.startswith(("http://", "https://"))
        and not any(word in haystack for word in BANNED_WORDS)
    )


def dedupe(items: list[RawItem], seen_urls: set[str], seen_hashes: set[str]) -> list[RawItem]:
    result: list[RawItem] = []
    urls = set(seen_urls)
    hashes = set(seen_hashes)
    for item in items:
        url = normalize_url(item.url)
        digest = content_hash(item)
        if url in urls or digest in hashes:
            continue
        urls.add(url)
        hashes.add(digest)
        result.append(item)
    return result


def extractive_summary(text: str, max_chars: int = 650) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip())
    result = ""
    for sentence in sentences[:4]:
        if len(result) + len(sentence) > max_chars:
            break
        result += sentence + " "
    return (result or text[:max_chars]).strip()


def needs_translation(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    cyrillic = sum(1 for c in letters if "\u0400" <= c <= "\u04ff")
    return cyrillic / len(letters) < 0.2


async def translate_to_russian(text: str) -> str:
    """Бесплатный публичный перевод на русский; при ошибке — оригинал."""
    if not text or not needs_translation(text):
        return text
    chunk = text[:500]
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                "https://api.mymemory.translated.net/get",
                params={"q": chunk, "langpair": "en|ru"},
            )
            response.raise_for_status()
            translated = response.json()["responseData"]["translatedText"].strip()
            if translated:
                return translated
    except Exception:
        pass
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": chunk},
            )
            response.raise_for_status()
            parts = response.json()[0]
            translated = "".join(part[0] for part in parts if part and part[0])
            if translated:
                return translated.strip()
    except Exception:
        pass
    return text


async def summarize(item: RawItem) -> str:
    """LLM, если настроен; иначе выжимка + перевод на русский."""
    text = extractive_summary(item.summary or item.title)
    if settings.has_llm:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    settings.llm_api_url,
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Ты редактор телеграм-канала про практические ИИ-инструменты. "
                                "Перескажи коротко, по делу, без воды, только на русском, 2-3 предложения.",
                            },
                            {
                                "role": "user",
                                "content": f"Заголовок: {item.title}\nИсточник: {item.source}\nТекст: {item.summary}",
                            },
                        ],
                    },
                )
                response.raise_for_status()
                llm_text = response.json()["choices"][0]["message"]["content"].strip()
                if llm_text:
                    text = llm_text
        except Exception:
            pass
    return await translate_to_russian(text)


def audience_for(text: str) -> str:
    lower = text.lower()
    if any(w in lower for w in ("продаж", "sales", "go-to-market", "clay")):
        return "отделы продаж и маркетинга"
    if any(w in lower for w in ("юрид", "legal", "cooley", "lec g")):
        return "юристы и внутренние юридические отделы"
    if any(w in lower for w in ("codex", "github", "разработ", "agent", "код")):
        return "разработчики и команды, внедряющие ИИ-агентов"
    if any(w in lower for w in ("support", "поддерж", "richpanel")):
        return "службы поддержки и клиентского сервиса"
    if any(w in lower for w in ("research", "исследован", "perplexity", "наук")):
        return "исследователи и аналитики"
    return "все, кто хочет применять ИИ в повседневной работе"


def render_post(item: RawItem, summary: str, title: str | None = None, source_name: str | None = None) -> str:
    """Более объёмный пост с структурой — читается интереснее одной строки."""
    headline = (title or item.title).strip()
    source = source_name or item.source
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", summary) if s.strip()]
    bullets = "".join(f"• {s}\n" for s in sentences[:3])
    audience = audience_for(headline + " " + summary)
    return (
        f"🤖 {headline}\n\n"
        f"Разобрали материал от {source} — что нового, как это работает и где пригодится.\n\n"
        f"📌 Что внутри:\n{bullets}\n"
        f"👥 Кому пригодится: {audience}.\n\n"
        f"Хотите детали и оригинальные примеры? Источник — по кнопке ниже 👇\n\n"
        f"Источник: {source}\n\n"
        f"{HASHTAGS}"
    )

