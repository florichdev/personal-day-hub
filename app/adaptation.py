"""Прозрачный движок адаптации: математика весов новостей и правила привычек."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.config import (
    GENTLE_MODE_MISS_THRESHOLD,
    INITIAL_WEIGHT,
    INTEREST_BOOST_MULTIPLIER,
    MAX_WEIGHT,
    MIN_WEIGHT,
    NEWS_SIGNAL_DELTAS,
    RECENCY_MAX_SCORE,
    RECENCY_MIN_SCORE,
    RECENCY_WINDOW_HOURS,
    SLOT_LABELS,
    SLOT_SHIFT_THRESHOLD,
)


def clamp_weight(value: float) -> float:
    """Ограничивает вес в границах [MIN_WEIGHT, MAX_WEIGHT] с округлением до 2 знаков."""
    clamped = max(MIN_WEIGHT, min(MAX_WEIGHT, value))
    return round(clamped, 2)


def parse_iso_utc(raw: str) -> datetime:
    """Парсит ISO-8601 строку в timezone-aware UTC datetime."""
    normalized = raw.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_recency_score(published_at: str, now: datetime | None = None) -> float:
    """Линейное затухание свежести за 7 дней от 1.00 до 0.30."""
    current = now or datetime.now(timezone.utc)
    try:
        pub = parse_iso_utc(published_at)
    except ValueError:
        return 0.60

    age_hours = max(0.0, (current - pub).total_seconds() / 3600.0)
    decay = (age_hours / RECENCY_WINDOW_HOURS) * (RECENCY_MAX_SCORE - RECENCY_MIN_SCORE)
    score = max(RECENCY_MIN_SCORE, min(RECENCY_MAX_SCORE, RECENCY_MAX_SCORE - decay))
    return round(score, 4)


def format_age_label(published_at: str, now: datetime | None = None) -> str:
    """Человекочитаемый возраст новости."""
    current = now or datetime.now(timezone.utc)
    try:
        pub = parse_iso_utc(published_at)
    except ValueError:
        return "недавно"

    seconds = max(0, int((current - pub).total_seconds()))
    if seconds < 3600:
        minutes = max(1, seconds // 60)
        return f"{minutes} мин назад"
    if seconds < 86400:
        return f"{seconds // 3600} ч назад"
    days = seconds // 86400
    return f"{days} дн. назад"


def compute_news_score(
    recency_score: float,
    category_weight: float,
    source_weight: float,
    interest_multiplier: float = 1.0,
) -> float:
    """Итоговый скоринг новости: score = recency_score * category_weight * source_weight * interest_multiplier."""
    return round(recency_score * category_weight * source_weight * interest_multiplier, 4)


def build_news_explanation(
    category: str,
    source: str,
    recency_score: float,
    category_weight: float,
    source_weight: float,
    score: float,
    interest_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Формирует прозрачное объяснение позиции карточки для блока «Почему показано здесь»."""
    interest_matched = interest_multiplier > 1.0
    formula_text = (
        f"свежесть {recency_score:.2f} × категория {category_weight:.2f} "
        f"× источник {source_weight:.2f} × интерес {interest_multiplier:.2f} = {score:.2f}"
    )

    reasons: list[str] = []
    if interest_matched:
        reasons.append(f"выбран интерес профиля «{category}» (×{interest_multiplier:.2f})")
    if category_weight > INITIAL_WEIGHT:
        reasons.append(f"категория «{category}» усилена ({category_weight:.2f})")
    elif category_weight < INITIAL_WEIGHT:
        reasons.append(f"категория «{category}» понижена ({category_weight:.2f})")

    if source_weight > INITIAL_WEIGHT:
        reasons.append(f"источник «{source}» усилен ({source_weight:.2f})")
    elif source_weight < INITIAL_WEIGHT:
        reasons.append(f"источник «{source}» понижен ({source_weight:.2f})")

    if not reasons:
        summary_text = (
            f"Базовые веса (1.00) без бонуса интересов: порядок определяется свежестью материала ({recency_score:.2f})."
        )
    else:
        summary_text = "Влияние адаптации и профиля: " + "; ".join(reasons) + "."

    return {
        "recency_score": round(recency_score, 2),
        "category_weight": round(category_weight, 2),
        "source_weight": round(source_weight, 2),
        "interest_multiplier": round(interest_multiplier, 2),
        "interest_matched": interest_matched,
        "formula_text": formula_text,
        "summary_text": summary_text,
    }


def rank_news_items(
    items: list[dict[str, Any]],
    category_weights: dict[str, float],
    source_weights: dict[str, float],
    now: datetime | None = None,
    include_hidden: bool = False,
    user_interests: set[str] | list[str] | None = None,
) -> list[dict[str, Any]]:
    """Рассчитывает скоринг (с учётом интересов профиля), объяснения и сортирует ленту новостей."""
    current = now or datetime.now(timezone.utc)
    interests_set = set(user_interests or ())
    scored: list[dict[str, Any]] = []

    for item in items:
        if not include_hidden and item.get("is_hidden"):
            continue
        recency = compute_recency_score(item["published_at"], now=current)
        cat_w = category_weights.get(item["category"], INITIAL_WEIGHT)
        src_w = source_weights.get(item["source"], INITIAL_WEIGHT)
        interest_mult = (
            INTEREST_BOOST_MULTIPLIER if item["category"] in interests_set else 1.0
        )
        score = compute_news_score(recency, cat_w, src_w, interest_multiplier=interest_mult)
        explanation = build_news_explanation(
            category=item["category"],
            source=item["source"],
            recency_score=recency,
            category_weight=cat_w,
            source_weight=src_w,
            score=score,
            interest_multiplier=interest_mult,
        )
        enriched = dict(item)
        enriched["score"] = score
        enriched["age_label"] = format_age_label(item["published_at"], now=current)
        enriched["explanation"] = explanation
        scored.append(enriched)

    # Детерминированная сортировка: score DESC, published_at DESC, id ASC
    scored.sort(key=lambda x: x["id"])
    scored.sort(key=lambda x: x["published_at"], reverse=True)
    scored.sort(key=lambda x: x["score"], reverse=True)

    for idx, entry in enumerate(scored, start=1):
        entry["rank"] = idx

    return scored


def describe_interests_feed_effect(
    selected_interests: list[str],
    added: list[str],
    removed: list[str],
    ranked_before: list[dict[str, Any]],
    ranked_after: list[dict[str, Any]],
) -> str:
    """Формирует прозрачное описание перестроения ленты после смены интересов профиля."""
    before_ranks = {row["id"]: row["rank"] for row in ranked_before}
    affected_cats = set(added) | set(removed)

    moved_up = 0
    moved_down = 0
    for row in ranked_after:
        rid = row["id"]
        if rid not in before_ranks:
            continue
        if affected_cats and row["category"] not in affected_cats:
            continue
        if row["rank"] < before_ranks[rid]:
            moved_up += 1
        elif row["rank"] > before_ranks[rid]:
            moved_down += 1

    parts: list[str] = []
    if selected_interests:
        parts.append(
            f"активные интересы: {', '.join(selected_interests)} (×{INTEREST_BOOST_MULTIPLIER:.2f})"
        )
    else:
        parts.append("интересы профиля сняты (множитель ×1.00)")

    if moved_up > 0:
        parts.append(f"поднято выше: {moved_up} карт.")
    if moved_down > 0:
        parts.append(f"опущено ниже: {moved_down} карт.")
    if moved_up == 0 and moved_down == 0:
        parts.append("порядок карточек сохранён")

    return "; ".join(parts)


@dataclass
class NewsSignalResult:
    effective_action: str
    applied: bool
    flag_updates: dict[str, bool]
    changes: list[dict[str, Any]]
    no_op_message: str | None = None


def evaluate_news_signal(
    item: dict[str, Any],
    action: str,
    category_weight: float,
    source_weight: float,
) -> NewsSignalResult:
    """
    Вычисляет изменение флагов и весов с защитой от накрутки:
    - like / bookmark работают как toggle (повторный клик снимает отметку и откатывает дельту);
    - read засчитывается строго 1 раз на новость;
    - hide скрывает новость и не начисляет повторный штраф.
    """
    is_liked = bool(item.get("is_liked"))
    is_bookmarked = bool(item.get("is_bookmarked"))
    is_read = bool(item.get("is_read"))
    is_hidden = bool(item.get("is_hidden"))

    flag_updates: dict[str, bool] = {}

    if action == "like":
        if is_liked:
            effective_action = "unlike"
            flag_updates["is_liked"] = False
        else:
            effective_action = "like"
            flag_updates["is_liked"] = True
    elif action == "bookmark":
        if is_bookmarked:
            effective_action = "unbookmark"
            flag_updates["is_bookmarked"] = False
        else:
            effective_action = "bookmark"
            flag_updates["is_bookmarked"] = True
    elif action == "read":
        if is_read:
            return NewsSignalResult(
                effective_action="read",
                applied=False,
                flag_updates={},
                changes=[],
                no_op_message="Сигнал чтения уже учтён для этой новости (повторный клик не накручивает вес).",
            )
        effective_action = "read"
        flag_updates["is_read"] = True
    elif action == "hide":
        if is_hidden:
            return NewsSignalResult(
                effective_action="hide",
                applied=False,
                flag_updates={},
                changes=[],
                no_op_message="Новость уже скрыта из ленты.",
            )
        effective_action = "hide"
        flag_updates["is_hidden"] = True
    else:
        raise ValueError(f"Неизвестное действие новости: {action}")

    deltas = NEWS_SIGNAL_DELTAS[effective_action]
    changes: list[dict[str, Any]] = []

    cat_delta = deltas["category"]
    if cat_delta != 0.0:
        new_cat = clamp_weight(category_weight + cat_delta)
        changes.append(
            {
                "entity_type": "category",
                "target": item["category"],
                "before": round(category_weight, 2),
                "after": new_cat,
                "delta": round(new_cat - category_weight, 2),
            }
        )

    src_delta = deltas["source"]
    if src_delta != 0.0:
        new_src = clamp_weight(source_weight + src_delta)
        changes.append(
            {
                "entity_type": "source",
                "target": item["source"],
                "before": round(source_weight, 2),
                "after": new_src,
                "delta": round(new_src - source_weight, 2),
            }
        )

    return NewsSignalResult(
        effective_action=effective_action,
        applied=True,
        flag_updates=flag_updates,
        changes=changes,
    )


def describe_feed_effect(
    item: dict[str, Any],
    effective_action: str,
    ranked_before: list[dict[str, Any]],
    ranked_after: list[dict[str, Any]],
) -> str:
    """Сравнивает позиции карточек до и после сигнала и формирует понятное описание сдвига."""
    before_ranks = {row["id"]: row["rank"] for row in ranked_before}
    after_ranks = {row["id"]: row["rank"] for row in ranked_after}

    item_id = item["id"]
    category = item["category"]
    source = item["source"]

    old_rank = before_ranks.get(item_id)
    new_rank = after_ranks.get(item_id)

    moved_up = 0
    moved_down = 0
    for row in ranked_after:
        rid = row["id"]
        if rid not in before_ranks:
            continue
        if row["category"] != category and row["source"] != source:
            continue
        if row["rank"] < before_ranks[rid]:
            moved_up += 1
        elif row["rank"] > before_ranks[rid]:
            moved_down += 1

    if effective_action == "hide":
        pos_part = f"Новость скрыта (была #{old_rank})" if old_rank else "Новость скрыта"
        if moved_down > 0:
            return f"{pos_part}; по теме «{category}» опущено ниже: {moved_down} карт."
        return f"{pos_part}; приоритет темы «{category}» понижен"

    parts: list[str] = []
    if old_rank is not None and new_rank is not None and old_rank != new_rank:
        parts.append(f"карточка: #{old_rank} → #{new_rank}")
    elif new_rank is not None:
        parts.append(f"позиция карточки: #{new_rank}")

    if effective_action in {"like", "bookmark", "read"}:
        if moved_up > 0:
            parts.append(f"поднято выше по теме: {moved_up} карт.")
        else:
            parts.append("карточки темы уже в топе ленты")
    else:  # unlike / unbookmark
        if moved_down > 0:
            parts.append(f"опущено ниже по теме: {moved_down} карт.")
        else:
            parts.append("вес откачен без смены позиций")

    return "; ".join(parts)


def format_news_toast(
    effective_action: str,
    changes: list[dict[str, Any]],
    feed_effect: str,
) -> str:
    """Формирует понятный тост для пользователя после действия с новостью."""
    action_prefixes = {
        "like": "Полезно",
        "unlike": "Оценка снята",
        "bookmark": "В закладках",
        "unbookmark": "Убрано из закладок",
        "read": "Прочитано",
        "hide": "Скрыто",
    }
    prefix = action_prefixes.get(effective_action, effective_action)

    weight_parts: list[str] = []
    for ch in changes:
        kind = "Категория" if ch["entity_type"] == "category" else "источник"
        weight_parts.append(f"{kind} {ch['target']}: {ch['before']:.2f} → {ch['after']:.2f}")

    weights_text = ", ".join(weight_parts) if weight_parts else "веса без изменений"
    return f"{prefix} · {weights_text} ({feed_effect})"


# ---------- Адаптация привычек ----------


def infer_time_slot(dt: datetime | None = None) -> str:
    """Определяет слот времени суток по часам."""
    current = dt or datetime.now()
    hour = current.hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


def compute_habit_streak(checkin_dates: set[str], reference_date: date) -> int:
    """Считает текущую серию выполнений подряд на выбранную дату."""
    cursor = reference_date
    if cursor.isoformat() not in checkin_dates:
        cursor = reference_date - timedelta(days=1)
        if cursor.isoformat() not in checkin_dates:
            return 0

    streak = 0
    while cursor.isoformat() in checkin_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def compute_missed_streak(
    checkin_dates: set[str],
    reference_date: date,
    created_date: date,
) -> int:
    """
    Считает количество пропусков подряд за дни до reference_date.
    Если привычка уже выполнена на reference_date, серия пропусков = 0.
    Дни до создания привычки не считаются пропусками.
    """
    if reference_date.isoformat() in checkin_dates:
        return 0

    missed = 0
    cursor = reference_date - timedelta(days=1)
    earliest = max(created_date, reference_date - timedelta(days=14))
    while cursor >= earliest:
        if cursor.isoformat() in checkin_dates:
            break
        missed += 1
        cursor -= timedelta(days=1)
    return missed


def evaluate_habit_adaptation(
    habit: dict[str, Any],
    checkins: list[dict[str, Any]],
    reference_date: date,
) -> dict[str, Any]:
    """
    Применяет два правила адаптации привычек:
    1. Мягкий режим при 2+ пропусках подряд -> повышенный приоритет в «Фокусе дня» + мини-цель.
    2. Сдвиг слота при 2+ чек-инах в другое время суток -> предложение перенести target_slot.
    """
    checkin_dates = {c["checkin_date"] for c in checkins}
    created_date = date.fromisoformat(habit["created_at"][:10])

    streak = compute_habit_streak(checkin_dates, reference_date)
    missed_streak = compute_missed_streak(checkin_dates, reference_date, created_date)

    gentle_mode = missed_streak >= GENTLE_MODE_MISS_THRESHOLD
    gentle_reason = (
        f"Пропущено {missed_streak} дн. подряд — включён мягкий режим, "
        f"привычка поднята в «Фокус дня» с мини-целью."
        if gentle_mode
        else None
    )

    # Правило 2: анализ последних 7 чек-инов по слотам
    target_slot = habit["target_slot"]
    dismissed_slot = habit.get("dismissed_slot")
    recent_checkins = sorted(checkins, key=lambda c: c["checkin_date"], reverse=True)[:7]

    slot_counts: dict[str, int] = {}
    slot_latest_date: dict[str, str] = {}
    for entry in recent_checkins:
        actual = entry["actual_slot"]
        if actual != target_slot:
            slot_counts[actual] = slot_counts.get(actual, 0) + 1
            if actual not in slot_latest_date:
                slot_latest_date[actual] = entry["checkin_date"]

    suggested_slot: str | None = None
    slot_shift_count = 0
    slot_shift_reason: str | None = None

    candidates = [
        (slot, count)
        for slot, count in slot_counts.items()
        if count >= SLOT_SHIFT_THRESHOLD and slot != dismissed_slot
    ]
    if candidates:
        candidates.sort(key=lambda pair: (pair[1], slot_latest_date[pair[0]]), reverse=True)
        suggested_slot, slot_shift_count = candidates[0]
        slot_shift_reason = (
            f"Отмечено {slot_shift_count} раз(а) в слот «{SLOT_LABELS[suggested_slot]}» "
            f"вместо «{SLOT_LABELS[target_slot]}» — предлагаем сдвинуть рекомендуемый слот."
        )

    # Приоритет для сортировки в «Фокусе дня»: 1 = мягкий режим, 2 = есть предложение слота, 3 = обычная
    if gentle_mode:
        priority_rank = 1
    elif suggested_slot is not None:
        priority_rank = 2
    else:
        priority_rank = 3

    return {
        "streak": streak,
        "adaptation": {
            "gentle_mode": gentle_mode,
            "missed_streak": missed_streak,
            "gentle_reason": gentle_reason,
            "suggested_slot": suggested_slot,
            "suggested_slot_label": SLOT_LABELS[suggested_slot] if suggested_slot else None,
            "slot_shift_count": slot_shift_count,
            "slot_shift_reason": slot_shift_reason,
            "priority_rank": priority_rank,
        },
    }
