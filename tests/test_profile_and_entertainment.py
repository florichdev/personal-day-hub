"""Тесты профиля пользователя (возраст, зодиак, интересы) и блока «Развлечения дня»."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.entertainment import (
    calculate_age,
    format_age_ru,
    get_daily_horoscope_and_affirmation,
    get_zodiac_sign,
    validate_birth_date,
)
from app.main import create_app


def test_birth_date_validation_rules():
    today = date(2026, 12, 8)
    assert validate_birth_date(None, today=today) is None
    assert validate_birth_date("", today=today) is None
    assert validate_birth_date("1995-07-15", today=today) == date(1995, 7, 15)

    with pytest.raises(ValueError, match="будущем"):
        validate_birth_date((today + timedelta(days=1)).isoformat(), today=today)

    with pytest.raises(ValueError, match="1900"):
        validate_birth_date("1899-12-31", today=today)

    with pytest.raises(ValueError, match="Некорректная дата"):
        validate_birth_date("1995-02-30", today=today)


def test_age_calculation_and_russian_pluralization():
    ref = date(2026, 12, 8)
    assert calculate_age(date(1996, 12, 8), today=ref) == 30
    assert calculate_age(date(1996, 12, 9), today=ref) == 29
    assert calculate_age(date(2005, 5, 1), today=ref) == 21

    assert format_age_ru(21) == "21 год"
    assert format_age_ru(22) == "22 года"
    assert format_age_ru(25) == "25 лет"
    assert format_age_ru(11) == "11 лет"


@pytest.mark.parametrize(
    ("bdate", "expected_key"),
    [
        (date(1995, 12, 22), "capricorn"),
        (date(1995, 1, 19), "capricorn"),
        (date(1995, 1, 20), "aquarius"),
        (date(1995, 2, 19), "pisces"),
        (date(1995, 3, 21), "aries"),
        (date(1995, 5, 14), "taurus"),
        (date(1995, 6, 1), "gemini"),
        (date(1995, 7, 10), "cancer"),
        (date(1995, 8, 1), "leo"),
        (date(1995, 9, 10), "virgo"),
        (date(1995, 10, 10), "libra"),
        (date(1995, 11, 10), "scorpio"),
        (date(1995, 12, 10), "sagittarius"),
    ],
)
def test_zodiac_sign_boundaries(bdate: date, expected_key: str):
    assert get_zodiac_sign(bdate)["key"] == expected_key


def test_profile_api_validation_and_persistence(tmp_db_path: Path):
    app1 = create_app(db_path=tmp_db_path, auto_fetch_rss=False)
    with TestClient(app1) as c1:
        # Ошибка при дате в будущем
        future = (date.today() + timedelta(days=5)).isoformat()
        bad_future = c1.put("/api/profile", json={"birth_date": future})
        assert bad_future.status_code == 422
        assert "будущем" in bad_future.json()["detail"].lower()

        # Ошибка при слишком старом годе
        bad_old = c1.put("/api/profile", json={"birth_date": "1850-01-01"})
        assert bad_old.status_code == 422

        # Корректное сохранение даты рождения и интересов
        ok = c1.put(
            "/api/profile",
            json={"birth_date": "1994-11-05", "interests": ["AI/ML", "Python/Backend"]},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["profile"]["zodiac"]["key"] == "scorpio"
        assert set(body["profile"]["interests"]) == {"AI/ML", "Python/Backend"}

    # Проверка сохранения профиля в SQLite после перезапуска приложения
    app2 = create_app(db_path=tmp_db_path, auto_fetch_rss=False)
    with TestClient(app2) as c2:
        prof = c2.get("/api/profile").json()
        assert prof["birth_date"] == "1994-11-05"
        assert prof["zodiac"]["key"] == "scorpio"
        assert set(prof["interests"]) == {"AI/ML", "Python/Backend"}


def test_profile_interests_boost_news_scoring_and_explanation(client: TestClient):
    feed_before = client.get("/api/news").json()
    tech_before = next(i for i in feed_before["items"] if i["category"] == "Tech/Продукты")
    assert tech_before["explanation"]["interest_multiplier"] == 1.0
    assert tech_before["explanation"]["interest_matched"] is False

    # Включаем интерес Tech/Продукты -> скоринг карточек этой категории умножается на 1.25
    upd = client.put("/api/profile", json={"interests": ["Tech/Продукты"]})
    assert upd.status_code == 200
    data = upd.json()
    assert "Tech/Продукты" in data["toast"]
    assert data["feed_effect"]

    tech_after = next(i for i in data["feed"]["items"] if i["id"] == tech_before["id"])
    assert tech_after["explanation"]["interest_multiplier"] == 1.25
    assert tech_after["explanation"]["interest_matched"] is True
    assert "интерес" in tech_after["explanation"]["formula_text"].lower()
    assert tech_after["score"] > tech_before["score"]

    # Смена интересов отражена в журнале адаптации
    adapt_state = client.get("/api/adaptation/state").json()
    assert any(log["domain"] == "profile" and log["action"] == "interests_updated" for log in adapt_state["logs"])


def test_entertainment_horoscope_determinism_and_missing_birth_date(client: TestClient):
    today = date.today()
    tomorrow = today + timedelta(days=1)

    e1 = client.get(f"/api/entertainment?date={today.isoformat()}").json()
    e1_repeat = client.get(f"/api/entertainment?date={today.isoformat()}").json()
    e2 = client.get(f"/api/entertainment?date={tomorrow.isoformat()}").json()

    assert "развлекательный" in e1["disclaimer"].lower()
    assert e1["horoscope"] == e1_repeat["horoscope"]
    assert e1["affirmation"] == e1_repeat["affirmation"]
    assert e1["requires_birth_date"] is False
    # При смене даты хотя бы одно из полей (установка или гороскоп) обновляется
    assert (e1["horoscope"], e1["affirmation"]) != (e2["horoscope"], e2["affirmation"])

    # Очистка даты рождения переводит гороскоп в понятное пустое состояние
    client.put("/api/profile", json={"birth_date": None})
    e_empty = client.get(f"/api/entertainment?date={today.isoformat()}").json()
    assert e_empty["requires_birth_date"] is True
    assert e_empty["horoscope"] is None
    assert e_empty["affirmation"]

    # Детерминизм функции напрямую
    z_leo = get_zodiac_sign(date(1995, 8, 5))
    z_virgo = get_zodiac_sign(date(1995, 9, 5))
    h_leo = get_daily_horoscope_and_affirmation(today, z_leo)
    h_virgo = get_daily_horoscope_and_affirmation(today, z_virgo)
    assert h_leo["horoscope"] != h_virgo["horoscope"]


def test_entertainment_tarot_draw_fixation_and_redraw(client: TestClient):
    today_iso = date.today().isoformat()

    # До клика пользователя карта не показывается
    initial = client.get(f"/api/entertainment?date={today_iso}").json()
    assert initial["tarot_card"] is None

    # Первое вытягивание фиксирует карту за датой
    first = client.post("/api/entertainment/tarot", json={"date": today_iso, "slot": 2, "redraw": False})
    assert first.status_code == 200
    card1 = first.json()["card"]
    assert first.json()["already_drawn"] is False
    assert card1["draw_count"] == 1
    assert card1["slot"] == 2

    # Повторный запрос без redraw возвращает ту же зафиксированную карту
    second = client.post("/api/entertainment/tarot", json={"date": today_iso, "slot": 3, "redraw": False})
    assert second.status_code == 200
    assert second.json()["already_drawn"] is True
    assert second.json()["card"]["id"] == card1["id"]

    # Явный redraw вытягивает другую карту и увеличивает draw_count
    redrawn = client.post("/api/entertainment/tarot", json={"date": today_iso, "slot": 1, "redraw": True})
    assert redrawn.status_code == 200
    card2 = redrawn.json()["card"]
    assert redrawn.json()["already_drawn"] is False
    assert card2["id"] != card1["id"]
    assert card2["draw_count"] == 2


def test_entertainment_dice_rolls_and_history(client: TestClient):
    # До первого броска результат пуст
    initial = client.get("/api/entertainment").json()
    assert initial["dice"]["last_roll"] is None
    assert initial["dice"]["total_rolls"] == 0

    values = []
    for idx in range(1, 4):
        res = client.post("/api/entertainment/dice")
        assert res.status_code == 200
        body = res.json()
        val = body["roll"]["value"]
        assert 1 <= val <= 6
        values.append(val)
        assert body["dice"]["total_rolls"] == idx
        assert body["dice"]["last_roll"]["value"] == val

    after = client.get("/api/entertainment").json()
    assert after["dice"]["total_rolls"] == 3
    assert [r["value"] for r in after["dice"]["history"]] == list(reversed(values))

