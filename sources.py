"""Источники контента: RSS, GitHub Trending, Hugging Face Daily Papers."""
from __future__ import annotations

import asyncio
import html
import re
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

USER_AGENT = "IIPoDeluBot/1.0 (+https://t.me/iipodelu_bot)"
FEEDS = {
    "Product Hunt": "https://www.producthunt.com/feed",
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google AI": "https://blog.google/technology/ai/rss/",
}


@dataclass(frozen=True)
class RawItem:
    title: str
    url: str
    summary: str
    source: str


def _clean_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


async def fetch_rss(client: httpx.AsyncClient, url: str, source: str) -> list[RawItem]:
    import xml.etree.ElementTree as ET

    response = await client.get(url)
    response.raise_for_status()
    root = ET.fromstring(response.text)
    items: list[RawItem] = []
    for node in root.iter("item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        summary = _clean_html(node.findtext("description") or "")[:1200]
        if title and link:
            items.append(RawItem(title=title, url=link, summary=summary, source=source))
    return items


async def fetch_github(client: httpx.AsyncClient) -> list[RawItem]:
    response = await client.get("https://github.com/trending")
    response.raise_for_status()
    slugs = re.findall(r'href="/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)"', response.text)
    seen: set[str] = set()
    items: list[RawItem] = []
    for slug in slugs:
        if slug in seen or slug.startswith(("topics/", "trending", "settings")):
            continue
        seen.add(slug)
        items.append(
            RawItem(
                title=f"GitHub Trending: {slug}",
                url=f"https://github.com/{slug}",
                summary="Проект набирает звёзды сегодня — стоящий кандидат в подборку инструментов.",
                source="GitHub",
            )
        )
        if len(items) >= 10:
            break
    return items


async def fetch_hf_papers(client: httpx.AsyncClient) -> list[RawItem]:
    response = await client.get("https://huggingface.co/api/daily_papers")
    response.raise_for_status()
    items: list[RawItem] = []
    for entry in response.json()[:10]:
        paper = entry.get("paper") or entry
        title = (paper.get("title") or "").strip()
        paper_id = paper.get("id") or entry.get("id")
        if not title or not paper_id:
            continue
        items.append(
            RawItem(
                title=title,
                url=f"https://huggingface.co/papers/{paper_id}",
                summary=(paper.get("summary") or paper.get("ai_keyword") or "")[:1200],
                source="Hugging Face",
            )
        )
    return items


async def get_image(url: str) -> str | None:
    """Берём картинку из Open Graph исходной статьи — без генерации и затрат."""
    if not url.startswith(("http://", "https://")):
        return None
    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=12
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            html = response.text[:200000]
        for pattern in (
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
        ):
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                return urljoin(url, html.unescape(match.group(1)))
    except Exception:
        pass
    return None


async def collect() -> list[RawItem]:
    """Собирает всё доступное; упавшие источники просто пропускаются."""
    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15
    ) as client:
        tasks = [fetch_rss(client, url, name) for name, url in FEEDS.items()]
        tasks += [fetch_github(client), fetch_hf_papers(client)]
        results = await asyncio.gather(*tasks, return_exceptions=True)
    items: list[RawItem] = []
    for result in results:
        if isinstance(result, list):
            items.extend(result)
    return items
