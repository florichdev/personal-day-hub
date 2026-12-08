"""Тесты правил адаптации привычек (мягкий режим и сдвиг слота времени)."""

from __future__ import annotations

from datetime import date, timedelta

from app.adaptation import evaluate_habit_adaptation


def _make_habit(
    target_slot: str = "morning",
    created_days_ago: int = 6,
    dismissed_slot: str | None = None,
    ref: date = date(2026, 12, 8),
) -> dict:
    created = (ref - timedelta(days=created_days_ago)).isoformat() + "T08:00:00+00:00"
    return {
        "id": 1,
        "title": "Чтение тех. литературы",
        "category": "Обучение",
        "target_slot": target_slot,
        "mini_goal": "2 страницы",
        "dismissed_slot": dismissed_slot,
        "created_at": created,
    }


def test_gentle_mode_triggers_after_two_consecutive_misses():
    today = date(2026, 12, 8)
    habit = _make_habit(created_days_ago=6, ref=today)
    checkins = [
        {"checkin_date": (today - timedelta(days=3)).isoformat(), "actual_slot": "morning"},
    ]
    res = evaluate_habit_adaptation(habit, checkins, today)
    ad = res["adaptation"]
    assert ad["missed_streak"] == 2
    assert ad["gentle_mode"] is True
    assert ad["priority_rank"] == 1
    assert "мягкий режим" in (ad["gentle_reason"] or "").lower()


def test_gentle_mode_not_triggered_on_new_habit_or_single_miss():
    today = date(2026, 12, 8)
    new_habit = _make_habit(created_days_ago=0, ref=today)
    res_new = evaluate_habit_adaptation(new_habit, [], today)
    assert res_new["adaptation"]["missed_streak"] == 0
    assert res_new["adaptation"]["gentle_mode"] is False

    older_habit = _make_habit(created_days_ago=5, ref=today)
    one_miss_checkins = [
        {"checkin_date": (today - timedelta(days=2)).isoformat(), "actual_slot": "morning"},
    ]
    res_one = evaluate_habit_adaptation(older_habit, one_miss_checkins, today)
    assert res_one["adaptation"]["missed_streak"] == 1
    assert res_one["adaptation"]["gentle_mode"] is False


def test_gentle_mode_clears_when_checked_in_on_reference_date():
    today = date(2026, 12, 8)
    habit = _make_habit(created_days_ago=6, ref=today)
    checkins = [
        {"checkin_date": (today - timedelta(days=4)).isoformat(), "actual_slot": "morning"},
        {"checkin_date": today.isoformat(), "actual_slot": "morning"},
    ]
    res = evaluate_habit_adaptation(habit, checkins, today)
    assert res["streak"] == 1
    assert res["adaptation"]["missed_streak"] == 0
    assert res["adaptation"]["gentle_mode"] is False


def test_slot_shift_suggestion_after_two_different_slot_checkins():
    today = date(2026, 12, 8)
    habit = _make_habit(target_slot="morning", created_days_ago=6, ref=today)
    checkins = [
        {"checkin_date": (today - timedelta(days=1)).isoformat(), "actual_slot": "evening"},
        {"checkin_date": today.isoformat(), "actual_slot": "evening"},
    ]
    res = evaluate_habit_adaptation(habit, checkins, today)
    ad = res["adaptation"]
    assert ad["suggested_slot"] == "evening"
    assert ad["suggested_slot_label"] == "Вечер"
    assert ad["slot_shift_count"] == 2
    assert "Вечер" in (ad["slot_shift_reason"] or "")


def test_slot_shift_respects_dismissed_slot():
    today = date(2026, 12, 8)
    habit = _make_habit(
        target_slot="morning",
        created_days_ago=6,
        dismissed_slot="evening",
        ref=today,
    )
    checkins = [
        {"checkin_date": (today - timedelta(days=1)).isoformat(), "actual_slot": "evening"},
        {"checkin_date": today.isoformat(), "actual_slot": "evening"},
    ]
    res = evaluate_habit_adaptation(habit, checkins, today)
    assert res["adaptation"]["suggested_slot"] is None

