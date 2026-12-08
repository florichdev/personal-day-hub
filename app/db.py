"""Слой репозитория поверх встроенного SQLite (sqlite3)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DEFAULT_DEMO_BIRTH_DATE, INITIAL_WEIGHT, NEWS_CATEGORIES, NEWS_SOURCES


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Чистый репозиторий SQLite с автоматической инициализацией и сидированием."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Создаёт таблицы, индексы и при первом запуске сидирует стартовые данные."""
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS calendar_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_date TEXT NOT NULL,
                    title TEXT NOT NULL,
                    event_time TEXT,
                    category TEXT NOT NULL DEFAULT 'Работа',
                    is_completed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_date ON calendar_events(event_date);

                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    target_slot TEXT NOT NULL CHECK(target_slot IN ('morning', 'afternoon', 'evening')),
                    mini_goal TEXT NOT NULL,
                    dismissed_slot TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS habit_checkins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
                    checkin_date TEXT NOT NULL,
                    actual_slot TEXT NOT NULL CHECK(actual_slot IN ('morning', 'afternoon', 'evening')),
                    is_mini_goal INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    UNIQUE(habit_id, checkin_date)
                );
                CREATE INDEX IF NOT EXISTS idx_checkins_habit_date
                    ON habit_checkins(habit_id, checkin_date);

                CREATE TABLE IF NOT EXISTS news_items (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    url TEXT NOT NULL,
                    category TEXT NOT NULL,
                    source TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    origin TEXT NOT NULL CHECK(origin IN ('rss', 'fallback')),
                    is_liked INTEGER NOT NULL DEFAULT 0,
                    is_bookmarked INTEGER NOT NULL DEFAULT 0,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    is_hidden INTEGER NOT NULL DEFAULT 0,
                    fetched_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_news_category ON news_items(category);

                CREATE TABLE IF NOT EXISTS adaptation_weights (
                    entity_type TEXT NOT NULL CHECK(entity_type IN ('category', 'source')),
                    entity_name TEXT NOT NULL,
                    initial_weight REAL NOT NULL DEFAULT 1.0,
                    current_weight REAL NOT NULL DEFAULT 1.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (entity_type, entity_name)
                );

                CREATE TABLE IF NOT EXISTS adaptation_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    domain TEXT NOT NULL CHECK(domain IN ('news', 'habit', 'profile', 'system')),
                    action TEXT NOT NULL,
                    entity_label TEXT NOT NULL,
                    changes_json TEXT NOT NULL,
                    reason TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_profile (
                    id INTEGER PRIMARY KEY CHECK(id = 1),
                    birth_date TEXT,
                    interests_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tarot_draws (
                    draw_date TEXT PRIMARY KEY,
                    card_id TEXT NOT NULL,
                    slot INTEGER NOT NULL DEFAULT 1,
                    draw_count INTEGER NOT NULL DEFAULT 1,
                    drawn_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dice_rolls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    value INTEGER NOT NULL CHECK(value BETWEEN 1 AND 6),
                    rolled_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._migrate_adaptation_log_if_needed(conn)
            self._ensure_default_weights(conn)
            self._ensure_profile_row(conn)
            seeded = conn.execute(
                "SELECT value FROM app_meta WHERE key = 'seeded'"
            ).fetchone()
            if not seeded:
                self._seed_demo_records(conn)

    def _migrate_adaptation_log_if_needed(self, conn: sqlite3.Connection) -> None:
        """Обновляет CHECK-ограничение adaptation_log для существующих локальных БД."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'adaptation_log'"
        ).fetchone()
        if row and row["sql"] and "'profile'" not in row["sql"]:
            conn.executescript(
                """
                ALTER TABLE adaptation_log RENAME TO adaptation_log_old;
                CREATE TABLE adaptation_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    domain TEXT NOT NULL CHECK(domain IN ('news', 'habit', 'profile', 'system')),
                    action TEXT NOT NULL,
                    entity_label TEXT NOT NULL,
                    changes_json TEXT NOT NULL,
                    reason TEXT NOT NULL
                );
                INSERT INTO adaptation_log (id, created_at, domain, action, entity_label, changes_json, reason)
                SELECT id, created_at, domain, action, entity_label, changes_json, reason
                FROM adaptation_log_old;
                DROP TABLE adaptation_log_old;
                """
            )

    def _ensure_profile_row(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO user_profile (id, birth_date, interests_json, updated_at)
            VALUES (1, ?, '[]', ?)
            """,
            (DEFAULT_DEMO_BIRTH_DATE, utc_now_iso()),
        )

    def _ensure_default_weights(self, conn: sqlite3.Connection) -> None:
        now = utc_now_iso()
        for category in NEWS_CATEGORIES:
            conn.execute(
                """
                INSERT OR IGNORE INTO adaptation_weights
                    (entity_type, entity_name, initial_weight, current_weight, updated_at)
                VALUES ('category', ?, ?, ?, ?)
                """,
                (category, INITIAL_WEIGHT, INITIAL_WEIGHT, now),
            )
        for source in NEWS_SOURCES:
            conn.execute(
                """
                INSERT OR IGNORE INTO adaptation_weights
                    (entity_type, entity_name, initial_weight, current_weight, updated_at)
                VALUES ('source', ?, ?, ?, ?)
                """,
                (source, INITIAL_WEIGHT, INITIAL_WEIGHT, now),
            )

    def _seed_demo_records(self, conn: sqlite3.Connection) -> None:
        today = date.today()
        now = utc_now_iso()
        created_week_ago = (today - timedelta(days=6)).isoformat() + "T08:00:00+00:00"

        # 4 стартовые привычки:
        # - №1 и №2 с активной серией
        # - №3 с 2 пропусками подряд -> сразу показывает «Мягкий режим» в «Фокусе дня»
        # - №4 для быстрого теста чек-инов и сдвига слота
        starter_habits = [
            (
                "Утренняя зарядка и стакан воды",
                "Здоровье",
                "morning",
                "5 минут лёгкой разминки + вода",
            ),
            (
                "Фокус-блок без мессенджеров (45 мин)",
                "Работа",
                "morning",
                "15 минут одной задачи без уведомлений",
            ),
            (
                "Чтение технической литературы",
                "Обучение",
                "evening",
                "Прочитать всего 2 страницы или 1 короткую статью",
            ),
            (
                "Итоги дня и план на завтра",
                "Планирование",
                "evening",
                "Выписать 1 главный результат дня",
            ),
        ]

        habit_ids: list[int] = []
        for title, category, target_slot, mini_goal in starter_habits:
            cur = conn.execute(
                """
                INSERT INTO habits (title, category, target_slot, mini_goal, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, category, target_slot, mini_goal, created_week_ago),
            )
            habit_ids.append(int(cur.lastrowid))

        # История чек-инов
        checkins_seed = [
            # Привычка 1: 3 дня подряд до вчера
            (habit_ids[0], (today - timedelta(days=3)).isoformat(), "morning", 0),
            (habit_ids[0], (today - timedelta(days=2)).isoformat(), "morning", 0),
            (habit_ids[0], (today - timedelta(days=1)).isoformat(), "morning", 0),
            # Привычка 2: 2 дня подряд до вчера
            (habit_ids[1], (today - timedelta(days=2)).isoformat(), "morning", 0),
            (habit_ids[1], (today - timedelta(days=1)).isoformat(), "morning", 0),
            # Привычка 3: была 3-4 дня назад, пропущена позавчера и вчера (missed_streak = 2 -> мягкий режим!)
            (habit_ids[2], (today - timedelta(days=4)).isoformat(), "evening", 0),
            (habit_ids[2], (today - timedelta(days=3)).isoformat(), "evening", 0),
            # Привычка 4: выполнена вчера вечером
            (habit_ids[3], (today - timedelta(days=1)).isoformat(), "evening", 0),
        ]
        for hid, cdate, slot, is_mini in checkins_seed:
            conn.execute(
                """
                INSERT INTO habit_checkins (habit_id, checkin_date, actual_slot, is_mini_goal, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (hid, cdate, slot, is_mini, now),
            )

        # Стартовые события календаря на текущую неделю
        starter_events = [
            (today.isoformat(), "Синхронизация по задачам недели", "10:00", "Работа", 1),
            (today.isoformat(), "Ревью архитектуры и API-контрактов", "14:30", "Работа", 0),
            (today.isoformat(), "Прогулка 30 минут без телефона", "19:00", "Личное", 0),
            ((today + timedelta(days=1)).isoformat(), "Подготовка демо и проверка метрик", "11:00", "Работа", 0),
            ((today + timedelta(days=2)).isoformat(), "Разбор сохранённых статей из ленты", "18:30", "Обучение", 0),
            ((today - timedelta(days=1)).isoformat(), "Планирование спринта", "10:30", "Работа", 1),
        ]
        for edate, title, etime, category, completed in starter_events:
            conn.execute(
                """
                INSERT INTO calendar_events (event_date, title, event_time, category, is_completed, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (edate, title, etime, category, completed, now),
            )

        conn.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('seeded', '1')"
        )

    # ---------- Метаданные ----------

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self.connection() as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
                (key, value),
            )

    # ---------- События календаря ----------

    def list_events_for_date(self, event_date: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM calendar_events
                WHERE event_date = ?
                ORDER BY is_completed ASC, COALESCE(event_time, '99:99') ASC, id ASC
                """,
                (event_date,),
            ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def list_events_in_range(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM calendar_events
                WHERE event_date BETWEEN ? AND ?
                """,
                (start_date, end_date),
            ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def create_event(
        self,
        event_date: str,
        title: str,
        event_time: str | None,
        category: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO calendar_events (event_date, title, event_time, category, is_completed, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (event_date, title, event_time, category, now),
            )
            row = conn.execute(
                "SELECT * FROM calendar_events WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return self._row_to_event(row)

    def update_event(self, event_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        if not updates:
            with self.connection() as conn:
                row = conn.execute(
                    "SELECT * FROM calendar_events WHERE id = ?", (event_id,)
                ).fetchone()
                return self._row_to_event(row) if row else None

        fields: list[str] = []
        values: list[Any] = []
        for key in ("title", "event_time", "category", "is_completed"):
            if key in updates:
                fields.append(f"{key} = ?")
                val = updates[key]
                values.append(int(val) if key == "is_completed" else val)
        values.append(event_id)

        with self.connection() as conn:
            cur = conn.execute(
                f"UPDATE calendar_events SET {', '.join(fields)} WHERE id = ?",
                values,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM calendar_events WHERE id = ?", (event_id,)
            ).fetchone()
            return self._row_to_event(row)

    def delete_event(self, event_id: int) -> bool:
        with self.connection() as conn:
            cur = conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
            return cur.rowcount > 0

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "event_date": row["event_date"],
            "title": row["title"],
            "event_time": row["event_time"],
            "category": row["category"],
            "is_completed": bool(row["is_completed"]),
            "created_at": row["created_at"],
        }

    # ---------- Привычки и чек-ины ----------

    def list_habits(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM habits ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def get_habit(self, habit_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM habits WHERE id = ?", (habit_id,)).fetchone()
            return dict(row) if row else None

    def create_habit(
        self,
        title: str,
        category: str,
        target_slot: str,
        mini_goal: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO habits (title, category, target_slot, mini_goal, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, category, target_slot, mini_goal, now),
            )
            row = conn.execute(
                "SELECT * FROM habits WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def delete_habit(self, habit_id: int) -> bool:
        with self.connection() as conn:
            cur = conn.execute("DELETE FROM habits WHERE id = ?", (habit_id,))
            return cur.rowcount > 0

    def list_all_checkins(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM habit_checkins ORDER BY checkin_date DESC"
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "habit_id": r["habit_id"],
                    "checkin_date": r["checkin_date"],
                    "actual_slot": r["actual_slot"],
                    "is_mini_goal": bool(r["is_mini_goal"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def list_checkins_for_habit(self, habit_id: int) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM habit_checkins WHERE habit_id = ? ORDER BY checkin_date DESC",
                (habit_id,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "habit_id": r["habit_id"],
                    "checkin_date": r["checkin_date"],
                    "actual_slot": r["actual_slot"],
                    "is_mini_goal": bool(r["is_mini_goal"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def list_checkins_in_range(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT habit_id, checkin_date FROM habit_checkins WHERE checkin_date BETWEEN ? AND ?",
                (start_date, end_date),
            ).fetchall()
            return [dict(r) for r in rows]

    def toggle_habit_checkin(
        self,
        habit_id: int,
        checkin_date: str,
        actual_slot: str,
        is_mini_goal: bool = False,
    ) -> bool:
        """Переключает чек-ин на дату. Возвращает True, если отметка добавлена, False если снята."""
        with self.connection() as conn:
            existing = conn.execute(
                "SELECT id FROM habit_checkins WHERE habit_id = ? AND checkin_date = ?",
                (habit_id, checkin_date),
            ).fetchone()
            if existing:
                conn.execute("DELETE FROM habit_checkins WHERE id = ?", (existing["id"],))
                return False

            conn.execute(
                """
                INSERT INTO habit_checkins (habit_id, checkin_date, actual_slot, is_mini_goal, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (habit_id, checkin_date, actual_slot, int(is_mini_goal), utc_now_iso()),
            )
            return True

    def update_habit_slot(self, habit_id: int, new_slot: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE habits SET target_slot = ?, dismissed_slot = NULL WHERE id = ?",
                (new_slot, habit_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM habits WHERE id = ?", (habit_id,)).fetchone()
            return dict(row)

    def dismiss_habit_slot_suggestion(self, habit_id: int, slot: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE habits SET dismissed_slot = ? WHERE id = ?",
                (slot, habit_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM habits WHERE id = ?", (habit_id,)).fetchone()
            return dict(row)

    # ---------- Новости ----------

    def count_news(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM news_items").fetchone()
            return int(row["cnt"])

    def list_news_items(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM news_items").fetchall()
            return [self._row_to_news(r) for r in rows]

    def get_news_item(self, item_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM news_items WHERE id = ?", (item_id,)
            ).fetchone()
            return self._row_to_news(row) if row else None

    def upsert_news_items(self, items: list[dict[str, Any]], replace_stale: bool = False) -> None:
        """Сохраняет новости в кэш SQLite, бережно сохраняя пользовательские флаги."""
        now = utc_now_iso()
        with self.connection() as conn:
            incoming_ids = {item["id"] for item in items}
            if replace_stale and incoming_ids:
                # Удаляем старые не-взаимодействовавшие карточки, чтобы лента оставалась свежей
                placeholders = ",".join("?" for _ in incoming_ids)
                conn.execute(
                    f"""
                    DELETE FROM news_items
                    WHERE id NOT IN ({placeholders})
                      AND is_bookmarked = 0
                      AND is_liked = 0
                    """,
                    tuple(incoming_ids),
                )

            for item in items:
                conn.execute(
                    """
                    INSERT INTO news_items
                        (id, title, summary, url, category, source, published_at, origin, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        title = excluded.title,
                        summary = excluded.summary,
                        url = excluded.url,
                        category = excluded.category,
                        source = excluded.source,
                        published_at = excluded.published_at,
                        origin = excluded.origin,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        item["id"],
                        item["title"],
                        item["summary"],
                        item["url"],
                        item["category"],
                        item["source"],
                        item["published_at"],
                        item["origin"],
                        now,
                    ),
                )
                # Гарантируем, что категория и источник зарегистрированы в таблице весов
                conn.execute(
                    """
                    INSERT OR IGNORE INTO adaptation_weights
                        (entity_type, entity_name, initial_weight, current_weight, updated_at)
                    VALUES ('category', ?, ?, ?, ?)
                    """,
                    (item["category"], INITIAL_WEIGHT, INITIAL_WEIGHT, now),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO adaptation_weights
                        (entity_type, entity_name, initial_weight, current_weight, updated_at)
                    VALUES ('source', ?, ?, ?, ?)
                    """,
                    (item["source"], INITIAL_WEIGHT, INITIAL_WEIGHT, now),
                )

    def update_news_flags(self, item_id: str, flag_updates: dict[str, bool]) -> None:
        if not flag_updates:
            return
        fields = [f"{k} = ?" for k in flag_updates]
        values: list[Any] = [int(v) for v in flag_updates.values()]
        values.append(item_id)
        with self.connection() as conn:
            conn.execute(
                f"UPDATE news_items SET {', '.join(fields)} WHERE id = ?",
                values,
            )

    @staticmethod
    def _row_to_news(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "summary": row["summary"],
            "url": row["url"],
            "category": row["category"],
            "source": row["source"],
            "published_at": row["published_at"],
            "origin": row["origin"],
            "is_liked": bool(row["is_liked"]),
            "is_bookmarked": bool(row["is_bookmarked"]),
            "is_read": bool(row["is_read"]),
            "is_hidden": bool(row["is_hidden"]),
            "fetched_at": row["fetched_at"],
        }

    # ---------- Веса и журнал адаптации ----------

    def get_weights_maps(self) -> tuple[dict[str, float], dict[str, float]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT entity_type, entity_name, current_weight FROM adaptation_weights"
            ).fetchall()
        categories: dict[str, float] = {}
        sources: dict[str, float] = {}
        for r in rows:
            if r["entity_type"] == "category":
                categories[r["entity_name"]] = float(r["current_weight"])
            else:
                sources[r["entity_name"]] = float(r["current_weight"])
        return categories, sources

    def list_weights(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT entity_type, entity_name, initial_weight, current_weight, updated_at
                FROM adaptation_weights
                ORDER BY entity_type ASC, current_weight DESC, entity_name ASC
                """
            ).fetchall()
        categories: list[dict[str, Any]] = []
        sources: list[dict[str, Any]] = []
        for r in rows:
            item = {
                "entity_type": r["entity_type"],
                "entity_name": r["entity_name"],
                "initial_weight": round(float(r["initial_weight"]), 2),
                "current_weight": round(float(r["current_weight"]), 2),
                "delta": round(float(r["current_weight"]) - float(r["initial_weight"]), 2),
                "updated_at": r["updated_at"],
            }
            if r["entity_type"] == "category":
                categories.append(item)
            else:
                sources.append(item)
        return categories, sources

    def set_weight(self, entity_type: str, entity_name: str, new_weight: float) -> None:
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO adaptation_weights
                    (entity_type, entity_name, initial_weight, current_weight, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(entity_type, entity_name) DO UPDATE SET
                    current_weight = excluded.current_weight,
                    updated_at = excluded.updated_at
                """,
                (entity_type, entity_name, INITIAL_WEIGHT, round(new_weight, 2), now),
            )

    def add_adaptation_log(
        self,
        domain: str,
        action: str,
        entity_label: str,
        changes: list[dict[str, Any]],
        reason: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        payload = json.dumps(changes, ensure_ascii=False)
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO adaptation_log (created_at, domain, action, entity_label, changes_json, reason)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, domain, action, entity_label, payload, reason),
            )
            return {
                "id": int(cur.lastrowid),
                "created_at": now,
                "domain": domain,
                "action": action,
                "entity_label": entity_label,
                "changes": changes,
                "reason": reason,
            }

    def list_adaptation_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM adaptation_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            try:
                changes = json.loads(r["changes_json"])
            except json.JSONDecodeError:
                changes = []
            result.append(
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "domain": r["domain"],
                    "action": r["action"],
                    "entity_label": r["entity_label"],
                    "changes": changes,
                    "reason": r["reason"],
                }
            )
        return result

    def count_adaptation_logs(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM adaptation_log").fetchone()
            return int(row["cnt"])

    # ---------- Профиль пользователя ----------

    def get_profile(self) -> dict[str, Any]:
        with self.connection() as conn:
            self._ensure_profile_row(conn)
            row = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
        try:
            interests = json.loads(row["interests_json"])
            if not isinstance(interests, list):
                interests = []
        except json.JSONDecodeError:
            interests = []
        return {
            "birth_date": row["birth_date"],
            "interests": [str(x) for x in interests],
            "updated_at": row["updated_at"],
        }

    def save_profile(self, birth_date: str | None, interests: list[str]) -> dict[str, Any]:
        now = utc_now_iso()
        payload = json.dumps(interests, ensure_ascii=False)
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO user_profile (id, birth_date, interests_json, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    birth_date = excluded.birth_date,
                    interests_json = excluded.interests_json,
                    updated_at = excluded.updated_at
                """,
                (birth_date, payload, now),
            )
        return {
            "birth_date": birth_date,
            "interests": list(interests),
            "updated_at": now,
        }

    # ---------- Развлечения дня (Таро и кубик) ----------

    def get_tarot_draw(self, draw_date: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM tarot_draws WHERE draw_date = ?",
                (draw_date,),
            ).fetchone()
        return dict(row) if row else None

    def save_tarot_draw(self, draw_date: str, card_id: str, slot: int, draw_count: int) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO tarot_draws (draw_date, card_id, slot, draw_count, drawn_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(draw_date) DO UPDATE SET
                    card_id = excluded.card_id,
                    slot = excluded.slot,
                    draw_count = excluded.draw_count,
                    drawn_at = excluded.drawn_at
                """,
                (draw_date, card_id, slot, draw_count, now),
            )
        return {
            "draw_date": draw_date,
            "card_id": card_id,
            "slot": slot,
            "draw_count": draw_count,
            "drawn_at": now,
        }

    def add_dice_roll(self, value: int) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            cur = conn.execute(
                "INSERT INTO dice_rolls (value, rolled_at) VALUES (?, ?)",
                (value, now),
            )
            return {
                "id": int(cur.lastrowid),
                "value": value,
                "rolled_at": now,
            }

    def list_dice_rolls(self, limit: int = 8) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM dice_rolls ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_dice_rolls(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM dice_rolls").fetchone()
            return int(row["cnt"])

    # ---------- Сбросы состояния ----------

    def reset_adaptation(self) -> None:
        """
        Сброс адаптации:
        - все веса новостей -> 1.00
        - очистка журнала сигналов
        - снятие скрытия и сигналов взаимодействия с новостей
        - сброс отклонённых предложений по слотам привычек
        Профиль, привычки, история чек-инов и события календаря сохраняются.
        """
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                "UPDATE adaptation_weights SET current_weight = ?, updated_at = ?",
                (INITIAL_WEIGHT, now),
            )
            conn.execute("DELETE FROM adaptation_log")
            conn.execute(
                "UPDATE news_items SET is_hidden = 0, is_liked = 0, is_bookmarked = 0, is_read = 0"
            )
            conn.execute("UPDATE habits SET dismissed_slot = NULL")

    def reset_demo_data(self) -> None:
        """Полный сброс БД к исходному демонстрационному состоянию."""
        with self.connection() as conn:
            conn.executescript(
                """
                DELETE FROM calendar_events;
                DELETE FROM habit_checkins;
                DELETE FROM habits;
                DELETE FROM news_items;
                DELETE FROM adaptation_weights;
                DELETE FROM adaptation_log;
                DELETE FROM user_profile;
                DELETE FROM tarot_draws;
                DELETE FROM dice_rolls;
                DELETE FROM app_meta;
                """
            )
            self._ensure_default_weights(conn)
            self._ensure_profile_row(conn)
            self._seed_demo_records(conn)

