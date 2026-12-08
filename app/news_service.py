"""Загрузка и парсинг публичных RSS/Atom-лент с параллельными запросами и offline-fallback."""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import (
    MAX_ITEMS_PER_RSS_FEED,
    NEWS_CATEGORIES,
    RSSFeedConfig,
    RSS_FEEDS,
    settings,
)
from app.db import Database, utc_now_iso


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(raw: str | None, max_length: int = 220) -> str:
    """Очищает HTML-теги, сущности и лишние пробелы."""
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    no_tags = _HTML_TAG_RE.sub(" ", unescaped)
    normalized = _WHITESPACE_RE.sub(" ", no_tags).strip()
    if len(normalized) <= max_length:
        return normalized
    clipped = normalized[:max_length].rsplit(" ", 1)[0].rstrip(".,;:-")
    return f"{clipped}…"


def parse_feed_datetime(raw: str | None, fallback: datetime | None = None) -> str:
    """Преобразует дату из RSS (RFC 2822) или Atom (ISO 8601) в ISO UTC."""
    default_dt = fallback or datetime.now(timezone.utc)
    if not raw or not raw.strip():
        return default_dt.replace(microsecond=0).isoformat()

    text = raw.strip()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except (TypeError, ValueError):
        pass

    try:
        iso_dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if iso_dt.tzinfo is None:
            iso_dt = iso_dt.replace(tzinfo=timezone.utc)
        return iso_dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except ValueError:
        return default_dt.replace(microsecond=0).isoformat()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, names: tuple[str, ...]) -> str | None:
    for child in element:
        if _local_name(child.tag) in names and child.text and child.text.strip():
            return child.text.strip()
    return None


def _extract_atom_link(entry: ET.Element) -> str:
    fallback_href = ""
    for child in entry:
        if _local_name(child.tag) == "link":
            href = (child.attrib.get("href") or "").strip()
            rel = (child.attrib.get("rel") or "alternate").strip().lower()
            if href and rel == "alternate":
                return href
            if href and not fallback_href:
                fallback_href = href
            if not href and child.text and child.text.strip():
                fallback_href = child.text.strip()
    return fallback_href


def is_safe_http_url(raw: str | None) -> bool:
    """Принимает только безопасные http:// и https:// URL с непустым хостом (отбрасывает javascript:, data: и др.)."""
    if not raw or not isinstance(raw, str):
        return False
    cleaned = raw.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return False
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _make_item_id(source: str, url: str, title: str) -> str:
    seed = f"{source}|{url or title}".encode("utf-8")
    digest = hashlib.sha1(seed).hexdigest()[:12]
    return f"rss-{digest}"


def parse_rss_xml(
    xml_text: str,
    category: str,
    source: str,
    limit: int = MAX_ITEMS_PER_RSS_FEED,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Парсит RSS 2.0 или Atom XML через стандартный xml.etree.ElementTree."""
    current = now or datetime.now(timezone.utc)
    root = ET.fromstring(xml_text.strip())
    root_name = _local_name(root.tag)

    raw_entries: list[ET.Element] = []
    is_atom = False

    if root_name == "feed":
        is_atom = True
        raw_entries = [child for child in root if _local_name(child.tag) == "entry"]
    else:
        channel = next((c for c in root if _local_name(c.tag) == "channel"), None)
        container = channel if channel is not None else root
        raw_entries = [child for child in container if _local_name(child.tag) == "item"]

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, entry in enumerate(raw_entries):
        if len(items) >= limit:
            break

        title = clean_text(_child_text(entry, ("title",)), max_length=160)
        if not title:
            continue

        if is_atom:
            url = _extract_atom_link(entry)
            summary_raw = _child_text(entry, ("summary", "content"))
            published_raw = _child_text(entry, ("published", "updated"))
        else:
            url = _child_text(entry, ("link", "guid")) or ""
            summary_raw = _child_text(entry, ("description", "summary", "encoded"))
            published_raw = _child_text(entry, ("pubdate", "date", "published", "updated"))

        if not is_safe_http_url(url):
            continue

        summary = clean_text(summary_raw, max_length=220)
        if not summary or summary.lower() in {"comments", "comment"}:
            summary = f"Материал из источника «{source}» — откройте для подробностей."
        published_at = parse_feed_datetime(
            published_raw,
            fallback=current - timedelta(hours=idx + 1),
        )
        item_id = _make_item_id(source, url, title)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        items.append(
            {
                "id": item_id,
                "title": title,
                "summary": summary,
                "url": url,
                "category": category,
                "source": source,
                "published_at": published_at,
                "origin": "rss",
            }
        )

    return items


def load_fallback_news(
    fallback_path: Path | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Загружает встроенный локальный набор демо-новостей с актуальными датами."""
    path = fallback_path or settings.fallback_news_path
    current = now or datetime.now(timezone.utc)
    raw_list = json.loads(path.read_text(encoding="utf-8"))

    items: list[dict[str, Any]] = []
    for entry in raw_list:
        url = str(entry.get("url", "")).strip()
        if not is_safe_http_url(url):
            continue
        age_hours = float(entry.get("age_hours", 6))
        published_at = (current - timedelta(hours=age_hours)).replace(microsecond=0).isoformat()
        items.append(
            {
                "id": str(entry["id"]),
                "title": str(entry["title"]),
                "summary": str(entry["summary"]),
                "url": url,
                "category": str(entry["category"]),
                "source": str(entry["source"]),
                "published_at": published_at,
                "origin": "fallback",
            }
        )
    return items


async def _fetch_single_feed(
    client: httpx.AsyncClient,
    feed: RSSFeedConfig,
) -> tuple[RSSFeedConfig, list[dict[str, Any]], str | None]:
    """Загружает и парсит одну RSS-ленту, возвращая (feed, items, error)."""
    try:
        response = await client.get(feed.url)
        response.raise_for_status()
        parsed = parse_rss_xml(
            response.text,
            category=feed.category,
            source=feed.source,
            limit=MAX_ITEMS_PER_RSS_FEED,
        )
        if not parsed:
            return feed, [], "пустая лента"
        return feed, parsed, None
    except Exception as exc:  # noqa: BLE001 — намеренно перехватываем любые сетевые/XML ошибки
        return feed, [], str(exc)


async def refresh_news_cache(
    db: Database,
    feeds: tuple[RSSFeedConfig, ...] = RSS_FEEDS,
    timeout: float | None = None,
    offline_mode: bool | None = None,
    fallback_path: Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """
    Параллельно загружает RSS-ленты и обновляет кэш SQLite.
    При недоступности сети или пустых результатах безопасно переключается на fallback_news.json.
    """
    use_offline = settings.offline_mode if offline_mode is None else offline_mode
    req_timeout = settings.rss_timeout_seconds if timeout is None else timeout
    now_iso = utc_now_iso()

    if use_offline:
        fallback_items = load_fallback_news(fallback_path=fallback_path)
        db.upsert_news_items(fallback_items, replace_stale=True)
        db.set_meta("news_mode", "fallback")
        db.set_meta("news_status_detail", "Демо-данные / оффлайн (включён OFFLINE_MODE)")
        db.set_meta("news_last_updated", now_iso)
        return {
            "mode": "fallback",
            "loaded_count": len(fallback_items),
            "ok_feeds": 0,
            "total_feeds": len(feeds),
            "status_detail": "Демо-данные / оффлайн (включён OFFLINE_MODE)",
        }

    headers = {
        "User-Agent": "PersonalDayHub/1.0 (Local Prototype RSS Reader)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    }

    if client is not None:
        results = await asyncio.gather(*(_fetch_single_feed(client, feed) for feed in feeds))
    else:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(req_timeout),
            follow_redirects=True,
            headers=headers,
        ) as owned_client:
            results = await asyncio.gather(
                *(_fetch_single_feed(owned_client, feed) for feed in feeds)
            )

    rss_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    ok_feeds = 0
    covered_categories: set[str] = set()

    for feed, items, err in results:
        if err is None and items:
            ok_feeds += 1
            covered_categories.add(feed.category)
            for item in items:
                canonical_url = item["url"].split("?", 1)[0].rstrip("/").lower()
                if canonical_url in seen_urls:
                    continue
                seen_urls.add(canonical_url)
                rss_items.append(item)

    total_feeds = len(feeds)

    if ok_feeds == 0:
        fallback_items = load_fallback_news(fallback_path=fallback_path)
        db.upsert_news_items(fallback_items, replace_stale=True)
        detail = "Демо-данные / оффлайн (RSS-источники недоступны)"
        db.set_meta("news_mode", "fallback")
        db.set_meta("news_status_detail", detail)
        db.set_meta("news_last_updated", now_iso)
        return {
            "mode": "fallback",
            "loaded_count": len(fallback_items),
            "ok_feeds": 0,
            "total_feeds": total_feeds,
            "status_detail": detail,
        }

    missing_categories = [cat for cat in NEWS_CATEGORIES if cat not in covered_categories]
    final_items = list(rss_items)

    if missing_categories:
        fallback_items = load_fallback_news(fallback_path=fallback_path)
        supplement = [item for item in fallback_items if item["category"] in missing_categories]
        final_items.extend(supplement)
        mode = "partial_rss"
        detail = (
            f"Частичный RSS ({ok_feeds}/{total_feeds} лент) + демо для: "
            + ", ".join(missing_categories)
        )
    else:
        mode = "rss"
        detail = f"RSS live: активно {ok_feeds} из {total_feeds} лент (все категории)"

    db.upsert_news_items(final_items, replace_stale=True)
    db.set_meta("news_mode", mode)
    db.set_meta("news_status_detail", detail)
    db.set_meta("news_last_updated", now_iso)

    return {
        "mode": mode,
        "loaded_count": len(final_items),
        "ok_feeds": ok_feeds,
        "total_feeds": total_feeds,
        "status_detail": detail,
    }


def ensure_fallback_seeded_sync(
    db: Database,
    fallback_path: Path | None = None,
) -> None:
    """Синхронно наполняет кэш новостей демо-набором, если таблица news_items пуста."""
    if db.count_news() > 0:
        return
    fallback_items = load_fallback_news(fallback_path=fallback_path)
    db.upsert_news_items(fallback_items, replace_stale=False)
    db.set_meta("news_mode", "fallback")
    db.set_meta("news_status_detail", "Демо-данные / оффлайн (нажмите «Обновить ленту» для RSS)")
    db.set_meta("news_last_updated", utc_now_iso())
