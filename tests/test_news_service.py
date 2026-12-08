"""Тесты RSS/Atom парсера на фикстурах и fallback при сетевых ошибках."""

from __future__ import annotations

import asyncio

import httpx

from app.config import RSSFeedConfig
from app.news_service import is_safe_http_url, parse_rss_xml, refresh_news_cache


RSS2_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Habr Python</title>
    <item>
      <title>Асинхронный FastAPI и SQLite</title>
      <link>https://habr.com/ru/articles/100001/</link>
      <description><![CDATA[<p>Практический разбор <b>SQLite WAL</b> и FastAPI.</p>]]></description>
      <pubDate>Tue, 08 Dec 2026 08:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Типизация в Python 3.12</title>
      <link>https://habr.com/ru/articles/100002/</link>
      <description>Новые возможности typing и Pydantic v2.</description>
      <pubDate>Mon, 07 Dec 2026 10:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

ATOM_FIXTURE = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Real Python</title>
  <entry>
    <title>Clean Python Architecture</title>
    <link rel="alternate" href="https://realpython.com/clean-architecture/" />
    <summary type="html">&lt;p&gt;Modular backend design without heavy frameworks.&lt;/p&gt;</summary>
    <published>2026-12-08T09:15:00Z</published>
  </entry>
</feed>
"""


def test_parse_rss2_fixture():
    items = parse_rss_xml(RSS2_FIXTURE, category="Python/Backend", source="Habr Python", limit=5)
    assert len(items) == 2
    assert items[0]["title"] == "Асинхронный FastAPI и SQLite"
    assert items[0]["url"] == "https://habr.com/ru/articles/100001/"
    assert "<p>" not in items[0]["summary"]
    assert "SQLite WAL" in items[0]["summary"]
    assert items[0]["origin"] == "rss"
    assert items[0]["published_at"].startswith("2026-12-08T08:00:00")


def test_parse_atom_fixture():
    items = parse_rss_xml(ATOM_FIXTURE, category="Python/Backend", source="Real Python", limit=5)
    assert len(items) == 1
    assert items[0]["title"] == "Clean Python Architecture"
    assert items[0]["url"] == "https://realpython.com/clean-architecture/"
    assert "Modular backend design" in items[0]["summary"]
    assert items[0]["published_at"].startswith("2026-12-08T09:15:00")


def test_refresh_news_cache_parallel_rss_success(db):
    feeds = (
        RSSFeedConfig("Habr Python", "Python/Backend", "https://mock.local/py"),
        RSSFeedConfig("Habr AI/ML", "AI/ML", "https://mock.local/ai"),
        RSSFeedConfig("Habr Frontend", "Web/Frontend", "https://mock.local/web"),
        RSSFeedConfig("Habr Tech", "Tech/Продукты", "https://mock.local/tech"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/py":
            return httpx.Response(200, text=RSS2_FIXTURE)
        return httpx.Response(200, text=ATOM_FIXTURE)

    async def _run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as mock_client:
            return await refresh_news_cache(db, feeds=feeds, offline_mode=False, client=mock_client)

    summary = asyncio.run(_run())
    assert summary["mode"] == "rss"
    assert summary["ok_feeds"] == 4
    assert db.get_meta("news_mode") == "rss"
    items = db.list_news_items()
    # Кросс-посты с одинаковым URL из разных лент дедуплицируются
    urls = [i["url"] for i in items]
    assert len(urls) == len(set(urls))
    assert all(i["origin"] == "rss" for i in items)


def test_refresh_news_cache_network_error_fallback(db):
    feeds = (
        RSSFeedConfig("Habr Python", "Python/Backend", "https://mock.local/fail1"),
        RSSFeedConfig("Real Python", "Python/Backend", "https://mock.local/fail2"),
    )

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network down", request=request)

    async def _run():
        transport = httpx.MockTransport(failing_handler)
        async with httpx.AsyncClient(transport=transport) as mock_client:
            return await refresh_news_cache(db, feeds=feeds, offline_mode=False, client=mock_client)

    summary = asyncio.run(_run())
    assert summary["mode"] == "fallback"
    assert summary["ok_feeds"] == 0
    assert db.get_meta("news_mode") == "fallback"
    items = db.list_news_items()
    assert len(items) == 16
    assert all(i["origin"] == "fallback" for i in items)


def test_refresh_news_cache_partial_rss_supplements_missing_categories(db):
    feeds = (
        RSSFeedConfig("Habr Python", "Python/Backend", "https://mock.local/ok"),
        RSSFeedConfig("Habr AI/ML", "AI/ML", "https://mock.local/fail"),
    )

    def partial_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200, text=RSS2_FIXTURE)
        return httpx.Response(503, text="Service Unavailable")

    async def _run():
        transport = httpx.MockTransport(partial_handler)
        async with httpx.AsyncClient(transport=transport) as mock_client:
            return await refresh_news_cache(db, feeds=feeds, offline_mode=False, client=mock_client)

    summary = asyncio.run(_run())
    assert summary["mode"] == "partial_rss"
    assert summary["ok_feeds"] == 1
    categories = {item["category"] for item in db.list_news_items()}
    assert {"Python/Backend", "AI/ML", "Web/Frontend", "Tech/Продукты"}.issubset(categories)


def test_rss_url_validation_rejects_dangerous_schemes():
    assert is_safe_http_url("https://habr.com/ru/articles/123/") is True
    assert is_safe_http_url("http://example.com/news") is True
    assert is_safe_http_url("javascript:alert(1)") is False
    assert is_safe_http_url("JAVASCRIPT:void(0)") is False
    assert is_safe_http_url("data:text/html,<script>alert(1)</script>") is False
    assert is_safe_http_url("vbscript:msgbox(1)") is False
    assert is_safe_http_url("file:///etc/passwd") is False
    assert is_safe_http_url("https://") is False
    assert is_safe_http_url("") is False

    malicious_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>XSS Link</title>
          <link>javascript:alert(1)</link>
          <description>Bad link</description>
        </item>
        <item>
          <title>Data Link</title>
          <link>data:text/html,hello</link>
          <description>Bad data link</description>
        </item>
        <item>
          <title>Safe Link</title>
          <link>https://realpython.com/safe-post/</link>
          <description>Valid article</description>
        </item>
      </channel>
    </rss>
    """
    parsed = parse_rss_xml(malicious_rss, category="Python/Backend", source="Real Python", limit=5)
    assert len(parsed) == 1
    assert parsed[0]["title"] == "Safe Link"
    assert parsed[0]["url"] == "https://realpython.com/safe-post/"
