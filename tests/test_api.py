"""Интеграционные тесты REST API, сброса адаптации и персистентности SQLite."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_calendar_and_events_crud(client: TestClient):
    today_iso = date.today().isoformat()

    # Недельный и месячный режимы календаря
    week_res = client.get(f"/api/calendar?date={today_iso}&view=week")
    assert week_res.status_code == 200
    assert len(week_res.json()["days"]) == 7

    month_res = client.get(f"/api/calendar?date={today_iso}&view=month")
    assert month_res.status_code == 200
    assert len(month_res.json()["days"]) >= 28

    # Создание события
    create_res = client.post(
        "/api/events",
        json={
            "event_date": today_iso,
            "title": "Тестовый созвон",
            "event_time": "16:00",
            "category": "Работа",
        },
    )
    assert create_res.status_code == 201
    event_id = create_res.json()["id"]
    assert create_res.json()["is_completed"] is False

    # Отметка выполненным
    patch_res = client.patch(f"/api/events/{event_id}", json={"is_completed": True})
    assert patch_res.status_code == 200
    assert patch_res.json()["is_completed"] is True

    # Удаление
    del_res = client.delete(f"/api/events/{event_id}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True


def test_habits_gentle_mode_and_slot_shift_flow(client: TestClient):
    today = date.today()
    yesterday = today - timedelta(days=1)

    habits_res = client.get(f"/api/habits?date={today.isoformat()}")
    assert habits_res.status_code == 200
    data = habits_res.json()
    assert data["total_count"] == 4
    # Среди стартовых привычек есть привычка в мягком режиме (2+ пропуска)
    assert any(h["adaptation"]["gentle_mode"] for h in data["focus_items"])

    # Создаём новую утреннюю привычку и отмечаем 2 раза в слот «Вечер»
    created = client.post(
        "/api/habits",
        json={
            "title": "Медитация",
            "category": "Здоровье",
            "target_slot": "morning",
            "mini_goal": "2 минуты дыхания",
        },
    ).json()
    hid = created["id"]

    r1 = client.post(
        f"/api/habits/{hid}/checkin",
        json={"date": yesterday.isoformat(), "actual_slot": "evening"},
    )
    assert r1.status_code == 200
    assert r1.json()["habit"]["adaptation"]["suggested_slot"] is None

    r2 = client.post(
        f"/api/habits/{hid}/checkin",
        json={"date": today.isoformat(), "actual_slot": "evening"},
    )
    assert r2.status_code == 200
    assert r2.json()["habit"]["adaptation"]["suggested_slot"] == "evening"
    assert "перенос слота" in r2.json()["toast"].lower()

    # Применяем предложение сдвига слота
    apply_res = client.post(
        f"/api/habits/{hid}/slot-suggestion?date={today.isoformat()}",
        json={"decision": "accept", "suggested_slot": "evening"},
    )
    assert apply_res.status_code == 200
    assert apply_res.json()["habit"]["target_slot"] == "evening"
    assert apply_res.json()["habit"]["adaptation"]["suggested_slot"] is None


def test_news_actions_toggle_read_once_and_hide(client: TestClient):
    feed = client.get("/api/news").json()
    assert feed["total_visible"] == 16
    target = feed["items"][-1]  # Берём более низкую карточку для наглядного сдвига вверх
    item_id = target["id"]
    cat_name = target["category"]

    # 1. Лайк включает оценку и поднимает вес
    like_res = client.post(f"/api/news/{item_id}/action", json={"action": "like"}).json()
    assert like_res["applied"] is True
    assert like_res["action"] == "like"
    assert cat_name in like_res["toast"]
    assert like_res["feed_effect"]

    # 2. Повторный лайк откатывает вес к 1.00 (toggle)
    unlike_res = client.post(f"/api/news/{item_id}/action", json={"action": "like"}).json()
    assert unlike_res["applied"] is True
    assert unlike_res["action"] == "unlike"
    cat_change = next(c for c in unlike_res["changes"] if c["entity_type"] == "category")
    assert cat_change["after"] == 1.00

    # 3. Сигнал «Прочитано» срабатывает 1 раз, второй клик не накручивает вес
    read1 = client.post(f"/api/news/{item_id}/action", json={"action": "read"}).json()
    assert read1["applied"] is True
    assert read1["changes"][0]["after"] == 1.10

    read2 = client.post(f"/api/news/{item_id}/action", json={"action": "read"}).json()
    assert read2["applied"] is False
    assert read2["changes"] == []

    # 4. Скрытие убирает карточку из видимой ленты и снижает веса
    hide_res = client.post(f"/api/news/{item_id}/action", json={"action": "hide"}).json()
    assert hide_res["applied"] is True
    assert hide_res["feed"]["hidden_count"] == 1
    assert all(i["id"] != item_id for i in hide_res["feed"]["items"])


def test_news_clamp_limits_via_api(client: TestClient):
    feed = client.get("/api/news").json()
    py_items = [i for i in feed["items"] if i["category"] == "Python/Backend"]
    assert len(py_items) == 4

    # Лайкаем и добавляем в закладки все 4 статьи Python/Backend:
    # 4 * (0.30 + 0.20 + 0.10) = +2.40 -> 1.00 + 2.40 = 3.40 -> clamp 3.00
    for item in py_items:
        client.post(f"/api/news/{item['id']}/action", json={"action": "like"})
        client.post(f"/api/news/{item['id']}/action", json={"action": "bookmark"})
        client.post(f"/api/news/{item['id']}/action", json={"action": "read"})

    state = client.get("/api/adaptation/state").json()
    py_weight = next(w for w in state["category_weights"] if w["entity_name"] == "Python/Backend")
    assert py_weight["current_weight"] == 3.00

    # Скрываем все 4 статьи AI/ML: 1.00 - 4 * 0.35 = -0.40 -> clamp 0.20
    ai_items = [i for i in feed["items"] if i["category"] == "AI/ML"]
    for item in ai_items:
        client.post(f"/api/news/{item['id']}/action", json={"action": "hide"})

    state_after = client.get("/api/adaptation/state").json()
    ai_weight = next(w for w in state_after["category_weights"] if w["entity_name"] == "AI/ML")
    assert ai_weight["current_weight"] == 0.20


def test_adaptation_reset_preserves_habits_and_events(client: TestClient):
    today_iso = date.today().isoformat()
    # Добавляем пользовательское событие и меняем веса новостей
    ev = client.post(
        "/api/events",
        json={"event_date": today_iso, "title": "Важная встреча", "category": "Работа"},
    ).json()
    feed = client.get("/api/news").json()
    client.post(f"/api/news/{feed['items'][0]['id']}/action", json={"action": "like"})
    client.post(f"/api/news/{feed['items'][1]['id']}/action", json={"action": "hide"})

    # Сбрасываем только адаптацию
    reset_res = client.post("/api/adaptation/reset")
    assert reset_res.status_code == 200

    state = client.get("/api/adaptation/state").json()
    assert state["signals_count"] == 0
    assert all(w["current_weight"] == 1.00 for w in state["category_weights"])
    assert all(w["current_weight"] == 1.00 for w in state["source_weights"])

    # Скрытая новость вернулась в ленту
    feed_after = client.get("/api/news").json()
    assert feed_after["hidden_count"] == 0
    assert feed_after["total_visible"] == 16

    # Пользовательское событие сохранилось
    cal_after = client.get(f"/api/calendar?date={today_iso}").json()
    assert any(e["id"] == ev["id"] for e in cal_after["events"])


def test_sqlite_persistence_across_app_restarts(tmp_db_path: Path):
    # Сессия 1: лайкаем новость и создаём событие
    app1 = create_app(db_path=tmp_db_path, auto_fetch_rss=False)
    with TestClient(app1) as c1:
        feed = c1.get("/api/news").json()
        first = feed["items"][0]
        c1.post(f"/api/news/{first['id']}/action", json={"action": "like"})
        cat_name = first["category"]

    # Сессия 2: полностью новый экземпляр приложения на той же SQLite БД
    app2 = create_app(db_path=tmp_db_path, auto_fetch_rss=False)
    with TestClient(app2) as c2:
        state = c2.get("/api/adaptation/state").json()
        cat_weight = next(w for w in state["category_weights"] if w["entity_name"] == cat_name)
        assert cat_weight["current_weight"] == 1.30
        assert state["signals_count"] == 1


def test_reset_demo_data_restores_initial_state(client: TestClient):
    today_iso = date.today().isoformat()
    client.post(
        "/api/events",
        json={"event_date": today_iso, "title": "Временное событие", "category": "Личное"},
    )
    feed = client.get("/api/news").json()
    client.post(f"/api/news/{feed['items'][0]['id']}/action", json={"action": "like"})

    res = client.post("/api/system/reset-demo")
    assert res.status_code == 200

    state = client.get("/api/adaptation/state").json()
    assert state["signals_count"] == 0
    assert all(w["current_weight"] == 1.00 for w in state["category_weights"])

    cal = client.get(f"/api/calendar?date={today_iso}").json()
    assert all(e["title"] != "Временное событие" for e in cal["events"])
    assert len(cal["events"]) == 3

