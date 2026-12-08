"""Тесты математики адаптации ленты новостей."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.adaptation import (
    clamp_weight,
    compute_news_score,
    compute_recency_score,
    describe_feed_effect,
    evaluate_news_signal,
    rank_news_items,
)


def _sample_item(
    item_id: str,
    category: str = "Python/Backend",
    source: str = "Habr Python",
    age_hours: float = 4.0,
    **flags,
) -> dict:
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    published = (now - timedelta(hours=age_hours)).isoformat()
    return {
        "id": item_id,
        "title": f"Title {item_id}",
        "summary": "Summary",
        "url": f"https://example.com/{item_id}",
        "category": category,
        "source": source,
        "published_at": published,
        "origin": "fallback",
        "is_liked": False,
        "is_bookmarked": False,
        "is_read": False,
        "is_hidden": False,
        **flags,
    }


def test_clamp_weight_bounds():
    assert clamp_weight(0.05) == 0.20
    assert clamp_weight(-1.0) == 0.20
    assert clamp_weight(1.35) == 1.35
    assert clamp_weight(3.50) == 3.00
    assert clamp_weight(10.0) == 3.00


def test_like_and_unlike_toggle_rollback():
    item = _sample_item("n1")
    res_on = evaluate_news_signal(item, "like", category_weight=1.00, source_weight=1.00)
    assert res_on.applied is True
    assert res_on.effective_action == "like"
    assert res_on.flag_updates == {"is_liked": True}
    assert res_on.changes[0]["after"] == 1.30
    assert res_on.changes[1]["after"] == 1.15

    # Повторный клик по той же новости работает как toggle и откатывает вес
    item["is_liked"] = True
    res_off = evaluate_news_signal(item, "like", category_weight=1.30, source_weight=1.15)
    assert res_off.applied is True
    assert res_off.effective_action == "unlike"
    assert res_off.flag_updates == {"is_liked": False}
    assert res_off.changes[0]["after"] == 1.00
    assert res_off.changes[1]["after"] == 1.00


def test_bookmark_and_unbookmark_toggle_rollback():
    item = _sample_item("n2")
    res_on = evaluate_news_signal(item, "bookmark", category_weight=1.00, source_weight=1.00)
    assert res_on.applied is True
    assert res_on.effective_action == "bookmark"
    assert res_on.changes[0]["after"] == 1.20
    assert res_on.changes[1]["after"] == 1.10

    item["is_bookmarked"] = True
    res_off = evaluate_news_signal(item, "bookmark", category_weight=1.20, source_weight=1.10)
    assert res_off.applied is True
    assert res_off.effective_action == "unbookmark"
    assert res_off.changes[0]["after"] == 1.00
    assert res_off.changes[1]["after"] == 1.00


def test_read_signal_counts_only_once():
    item = _sample_item("n3")
    first = evaluate_news_signal(item, "read", category_weight=1.00, source_weight=1.00)
    assert first.applied is True
    assert first.flag_updates == {"is_read": True}
    assert len(first.changes) == 1
    assert first.changes[0]["entity_type"] == "category"
    assert first.changes[0]["after"] == 1.10

    # Повторное чтение не должно накручивать вес
    item["is_read"] = True
    second = evaluate_news_signal(item, "read", category_weight=1.10, source_weight=1.00)
    assert second.applied is False
    assert second.changes == []
    assert second.flag_updates == {}


def test_hide_signal_drops_weights_and_excludes_from_feed():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    item1 = _sample_item("n1", category="AI/ML", source="Habr AI/ML", age_hours=2)
    item2 = _sample_item("n2", category="Python/Backend", source="Habr Python", age_hours=5)

    res = evaluate_news_signal(item1, "hide", category_weight=1.00, source_weight=1.00)
    assert res.applied is True
    assert res.flag_updates == {"is_hidden": True}
    assert res.changes[0]["after"] == 0.65
    assert res.changes[1]["after"] == 0.80

    item1["is_hidden"] = True
    ranked = rank_news_items(
        [item1, item2],
        {"AI/ML": 0.65, "Python/Backend": 1.00},
        {"Habr AI/ML": 0.80, "Habr Python": 1.00},
        now=now,
    )
    assert [row["id"] for row in ranked] == ["n2"]

    # Повторное скрытие — no-op
    repeat = evaluate_news_signal(item1, "hide", category_weight=0.65, source_weight=0.80)
    assert repeat.applied is False


def test_score_reranking_and_feed_effect_description():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    fresh_web = _sample_item("web1", category="Web/Frontend", source="web.dev", age_hours=2)
    older_py = _sample_item("py1", category="Python/Backend", source="Habr Python", age_hours=24)

    rec_py = compute_recency_score(older_py["published_at"], now=now)
    assert compute_news_score(rec_py, 1.30, 1.15) > compute_news_score(rec_py, 1.00, 1.00)

    ranked_before = rank_news_items(
        [fresh_web, older_py],
        {"Web/Frontend": 1.00, "Python/Backend": 1.00},
        {"web.dev": 1.00, "Habr Python": 1.00},
        now=now,
    )
    assert [r["id"] for r in ranked_before] == ["web1", "py1"]

    ranked_after = rank_news_items(
        [fresh_web, older_py],
        {"Web/Frontend": 1.00, "Python/Backend": 1.30},
        {"web.dev": 1.00, "Habr Python": 1.15},
        now=now,
    )
    assert [r["id"] for r in ranked_after] == ["py1", "web1"]

    effect = describe_feed_effect(older_py, "like", ranked_before, ranked_after)
    assert "#2 → #1" in effect
    assert "поднято выше" in effect

