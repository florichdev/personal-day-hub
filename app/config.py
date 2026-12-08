"""Конфигурация приложения, RSS-источников и параметров движка адаптации."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(env_path: Path) -> None:
    """Минималистичная загрузка .env без сторонних зависимостей."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class RSSFeedConfig:
    source: str
    category: str
    url: str


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    db_path: Path
    fallback_news_path: Path
    host: str
    port: int
    rss_timeout_seconds: float
    offline_mode: bool


def build_settings() -> Settings:
    raw_db = os.getenv("APP_DB_PATH", "data/app.db")
    db_path = Path(raw_db)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    return Settings(
        base_dir=BASE_DIR,
        db_path=db_path,
        fallback_news_path=BASE_DIR / "data" / "fallback_news.json",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "8000")),
        rss_timeout_seconds=float(os.getenv("RSS_TIMEOUT_SECONDS", "4.0")),
        offline_mode=os.getenv("OFFLINE_MODE", "0").strip().lower() in {"1", "true", "yes"},
    )


settings = build_settings()

# 4 категории × 2 источника (стабильно доступные из РФ хабы Хабра + международные ленты)
RSS_FEEDS: tuple[RSSFeedConfig, ...] = (
    RSSFeedConfig(
        source="Habr Python",
        category="Python/Backend",
        url="https://habr.com/ru/rss/hubs/python/articles/?fl=ru",
    ),
    RSSFeedConfig(
        source="Real Python",
        category="Python/Backend",
        url="https://realpython.com/atom.xml",
    ),
    RSSFeedConfig(
        source="Habr AI/ML",
        category="AI/ML",
        url="https://habr.com/ru/rss/hubs/machine_learning/articles/?fl=ru",
    ),
    RSSFeedConfig(
        source="Hugging Face Blog",
        category="AI/ML",
        url="https://huggingface.co/blog/feed.xml",
    ),
    RSSFeedConfig(
        source="Habr Frontend",
        category="Web/Frontend",
        url="https://habr.com/ru/rss/hubs/webdev/articles/?fl=ru",
    ),
    RSSFeedConfig(
        source="web.dev",
        category="Web/Frontend",
        url="https://web.dev/static/blog/feed.xml",
    ),
    RSSFeedConfig(
        source="Habr Tech",
        category="Tech/Продукты",
        url="https://habr.com/ru/rss/hubs/productpm/articles/?fl=ru",
    ),
    RSSFeedConfig(
        source="Hacker News",
        category="Tech/Продукты",
        url="https://news.ycombinator.com/rss",
    ),
)

NEWS_CATEGORIES: tuple[str, ...] = tuple(dict.fromkeys(feed.category for feed in RSS_FEEDS))
NEWS_SOURCES: tuple[str, ...] = tuple(dict.fromkeys(feed.source for feed in RSS_FEEDS))

# Параметры движка адаптации новостей
INITIAL_WEIGHT: float = 1.00
MIN_WEIGHT: float = 0.20
MAX_WEIGHT: float = 3.00
INTEREST_BOOST_MULTIPLIER: float = 1.25
DEFAULT_DEMO_BIRTH_DATE: str = "1996-05-14"

RECENCY_WINDOW_HOURS: float = 168.0  # 7 дней
RECENCY_MIN_SCORE: float = 0.30
RECENCY_MAX_SCORE: float = 1.00

# Дельты изменения весов (включая симметричный откат для toggle like/bookmark)
NEWS_SIGNAL_DELTAS: dict[str, dict[str, float]] = {
    "like": {"category": 0.30, "source": 0.15},
    "unlike": {"category": -0.30, "source": -0.15},
    "bookmark": {"category": 0.20, "source": 0.10},
    "unbookmark": {"category": -0.20, "source": -0.10},
    "read": {"category": 0.10, "source": 0.00},
    "hide": {"category": -0.35, "source": -0.20},
}

# Параметры движка адаптации привычек
TIME_SLOTS: tuple[str, ...] = ("morning", "afternoon", "evening")
SLOT_LABELS: dict[str, str] = {
    "morning": "Утро",
    "afternoon": "День",
    "evening": "Вечер",
}
GENTLE_MODE_MISS_THRESHOLD: int = 2
SLOT_SHIFT_THRESHOLD: int = 2
MAX_ITEMS_PER_RSS_FEED: int = 3
