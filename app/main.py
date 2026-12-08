"""FastAPI-приложение: REST API, жизненный цикл SQLite/RSS и раздача статики."""

from __future__ import annotations

import calendar as py_calendar
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.adaptation import (
    describe_feed_effect,
    describe_interests_feed_effect,
    evaluate_habit_adaptation,
    evaluate_news_signal,
    format_news_toast,
    infer_time_slot,
    rank_news_items,
)
from app.config import (
    INITIAL_WEIGHT,
    INTEREST_BOOST_MULTIPLIER,
    MAX_WEIGHT,
    MIN_WEIGHT,
    NEWS_CATEGORIES,
    SLOT_LABELS,
    settings,
)
from app.db import Database
from app.entertainment import (
    DICE_PROMPTS,
    TAROT_BY_ID,
    calculate_age,
    draw_tarot_card,
    format_age_ru,
    get_daily_horoscope_and_affirmation,
    get_zodiac_sign,
    roll_dice,
    validate_birth_date,
)
from app.news_service import ensure_fallback_seeded_sync, refresh_news_cache
from app.schemas import (
    AdaptationChangeOut,
    AdaptationLogOut,
    AdaptationStateResponse,
    CalendarDaySummary,
    CalendarResponse,
    CalendarViewType,
    DiceRollOut,
    DiceRollResponse,
    DiceStateOut,
    EntertainmentResponse,
    EventCreate,
    EventOut,
    EventUpdate,
    HabitActionResponse,
    HabitAdaptationInfo,
    HabitAdaptationSummaryOut,
    HabitCheckinRequest,
    HabitCreate,
    HabitOut,
    HabitsResponse,
    HabitSlotSuggestionRequest,
    NewsActionRequest,
    NewsActionResponse,
    NewsFeedResponse,
    NewsItemOut,
    NewsRefreshResponse,
    ProfileOut,
    ProfileUpdateRequest,
    ProfileUpdateResponse,
    ResetResponse,
    TarotCardOut,
    TarotDrawRequest,
    TarotDrawResponse,
    WeightItemOut,
    ZodiacOut,
)


STATIC_DIR = Path(__file__).resolve().parent / "static"

RUSSIAN_MONTHS = (
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)

NEWS_MODE_LABELS = {
    "rss": "RSS live",
    "partial_rss": "Частичный RSS + демо",
    "fallback": "Демо-данные / оффлайн",
}

NEWS_ACTION_TITLES = {
    "like": "Полезно",
    "unlike": "Снятие оценки «Полезно»",
    "bookmark": "Добавление в закладки",
    "unbookmark": "Удаление из закладок",
    "read": "Открытие / чтение",
    "hide": "Скрытие (не интересно)",
}


def _parse_date_or_today(raw_date: str | None) -> date:
    if not raw_date:
        return date.today()
    try:
        return date.fromisoformat(raw_date)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Некорректный формат даты (нужен YYYY-MM-DD)") from exc


def _build_habit_out(
    habit: dict[str, Any],
    checkins: list[dict[str, Any]],
    ref_date: date,
) -> HabitOut:
    eval_result = evaluate_habit_adaptation(habit, checkins, ref_date)
    ref_iso = ref_date.isoformat()
    checkin_on_date = next((c for c in checkins if c["checkin_date"] == ref_iso), None)

    slot_on_date = checkin_on_date["actual_slot"] if checkin_on_date else None
    return HabitOut(
        id=habit["id"],
        title=habit["title"],
        category=habit["category"],
        target_slot=habit["target_slot"],
        target_slot_label=SLOT_LABELS[habit["target_slot"]],
        mini_goal=habit["mini_goal"],
        streak=eval_result["streak"],
        checked_on_date=checkin_on_date is not None,
        checkin_slot_on_date=slot_on_date,
        checkin_slot_label_on_date=SLOT_LABELS[slot_on_date] if slot_on_date else None,
        is_mini_goal_on_date=bool(checkin_on_date["is_mini_goal"]) if checkin_on_date else False,
        adaptation=HabitAdaptationInfo(**eval_result["adaptation"]),
    )


ENTERTAINMENT_DISCLAIMER = (
    "Гороскоп, установка дня, карта Таро и кубик носят исключительно развлекательный характер."
)
TAROT_RULE_TEXT = (
    "Карта фиксируется на выбранный день. При желании можно явно нажать «Вытянуть другую карту»."
)
DICE_RULE_TEXT = (
    "Повторный бросок без ограничений — последний результат и мини-история сохраняются в БД."
)


def _build_profile_out(raw_profile: dict[str, Any]) -> ProfileOut:
    birth_raw = raw_profile.get("birth_date")
    age: int | None = None
    age_label: str | None = None
    zodiac: ZodiacOut | None = None

    if birth_raw:
        try:
            parsed = date.fromisoformat(birth_raw)
            age = calculate_age(parsed)
            age_label = format_age_ru(age)
            zodiac = ZodiacOut(**get_zodiac_sign(parsed))
        except ValueError:
            birth_raw = None

    valid_interests = [i for i in raw_profile.get("interests", []) if i in NEWS_CATEGORIES]
    return ProfileOut(
        birth_date=birth_raw,
        age=age,
        age_label=age_label,
        zodiac=zodiac,
        interests=valid_interests,
        available_interests=list(NEWS_CATEGORIES),
        interest_boost_multiplier=INTEREST_BOOST_MULTIPLIER,
        updated_at=raw_profile.get("updated_at"),
    )


def _build_tarot_card_out(draw_row: dict[str, Any] | None) -> TarotCardOut | None:
    if not draw_row:
        return None
    card = TAROT_BY_ID.get(draw_row["card_id"])
    if not card:
        return None
    return TarotCardOut(
        id=card["id"],
        roman=card["roman"],
        name=card["name"],
        theme=card["theme"],
        meaning=card["meaning"],
        advice=card["advice"],
        slot=int(draw_row["slot"]),
        draw_date=draw_row["draw_date"],
        draw_count=int(draw_row["draw_count"]),
        drawn_at=draw_row["drawn_at"],
    )


def _build_dice_state(db: Database) -> DiceStateOut:
    rows = db.list_dice_rolls(limit=8)
    history = [
        DiceRollOut(
            id=int(r["id"]),
            value=int(r["value"]),
            message=DICE_PROMPTS[int(r["value"])],
            rolled_at=r["rolled_at"],
        )
        for r in rows
    ]
    return DiceStateOut(
        last_roll=history[0] if history else None,
        history=history,
        total_rolls=db.count_dice_rolls(),
        rule_text=DICE_RULE_TEXT,
    )


def _build_news_feed_response(
    db: Database,
    feed_filter: str = "all",
    category: str | None = None,
) -> NewsFeedResponse:
    all_items = db.list_news_items()
    cat_weights, src_weights = db.get_weights_maps()
    user_interests = db.get_profile().get("interests", [])
    ranked_visible = rank_news_items(
        all_items,
        cat_weights,
        src_weights,
        include_hidden=False,
        user_interests=user_interests,
    )

    hidden_count = sum(1 for item in all_items if item["is_hidden"])
    bookmarked_count = sum(1 for item in ranked_visible if item["is_bookmarked"])

    filtered = ranked_visible
    if feed_filter == "bookmarked":
        filtered = [item for item in filtered if item["is_bookmarked"]]
    if category and category != "all":
        filtered = [item for item in filtered if item["category"] == category]

    mode = db.get_meta("news_mode", "fallback") or "fallback"
    if mode not in NEWS_MODE_LABELS:
        mode = "fallback"

    return NewsFeedResponse(
        mode=mode,  # type: ignore[arg-type]
        mode_label=NEWS_MODE_LABELS[mode],
        status_detail=db.get_meta("news_status_detail", "Демо-данные / оффлайн") or "",
        last_updated=db.get_meta("news_last_updated"),
        total_visible=len(ranked_visible),
        hidden_count=hidden_count,
        bookmarked_count=bookmarked_count,
        categories=list(NEWS_CATEGORIES),
        items=[NewsItemOut(**item) for item in filtered],
    )


def create_app(
    db_path: Path | None = None,
    auto_fetch_rss: bool = True,
) -> FastAPI:
    """Фабрика FastAPI-приложения (удобна как для запуска, так и для изолированных тестов)."""
    db = Database(db_path or settings.db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_db()
        if db.count_news() == 0:
            if auto_fetch_rss and not settings.offline_mode:
                await refresh_news_cache(db)
            else:
                ensure_fallback_seeded_sync(db)
        yield

    application = FastAPI(
        title="Personal Day Hub",
        version="1.0.0",
        description="Личный календарь, привычки и персональная лента новостей с прозрачной адаптацией.",
        lifespan=lifespan,
    )
    application.state.db = db
    application.state.auto_fetch_rss = auto_fetch_rss

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # ---------- Календарь и события ----------

    @application.get("/api/calendar", response_model=CalendarResponse)
    def get_calendar(
        selected: str | None = Query(default=None, alias="date"),
        view: CalendarViewType = Query(default="week"),
    ) -> CalendarResponse:
        selected_date = _parse_date_or_today(selected)
        today = date.today()

        if view == "month":
            first_of_month = selected_date.replace(day=1)
            _, days_in_month = py_calendar.monthrange(selected_date.year, selected_date.month)
            last_of_month = selected_date.replace(day=days_in_month)
            start_day = first_of_month - timedelta(days=first_of_month.weekday())
            end_day = last_of_month + timedelta(days=(6 - last_of_month.weekday()))
        else:
            start_day = selected_date - timedelta(days=selected_date.weekday())
            end_day = start_day + timedelta(days=6)

        events_in_range = db.list_events_in_range(start_day.isoformat(), end_day.isoformat())
        checkins_in_range = db.list_checkins_in_range(start_day.isoformat(), end_day.isoformat())

        events_by_day: dict[str, list[dict[str, Any]]] = {}
        for ev in events_in_range:
            events_by_day.setdefault(ev["event_date"], []).append(ev)

        checkins_by_day: dict[str, int] = {}
        for ck in checkins_in_range:
            checkins_by_day[ck["checkin_date"]] = checkins_by_day.get(ck["checkin_date"], 0) + 1

        days: list[CalendarDaySummary] = []
        cursor = start_day
        while cursor <= end_day:
            iso = cursor.isoformat()
            day_events = events_by_day.get(iso, [])
            days.append(
                CalendarDaySummary(
                    date=iso,
                    day_number=cursor.day,
                    weekday=cursor.weekday(),
                    is_today=(cursor == today),
                    is_selected=(cursor == selected_date),
                    in_current_month=(cursor.month == selected_date.month),
                    events_count=len(day_events),
                    completed_events_count=sum(1 for e in day_events if e["is_completed"]),
                    checkins_count=checkins_by_day.get(iso, 0),
                )
            )
            cursor += timedelta(days=1)

        selected_events = db.list_events_for_date(selected_date.isoformat())
        month_label = f"{RUSSIAN_MONTHS[selected_date.month]} {selected_date.year}"

        return CalendarResponse(
            selected_date=selected_date.isoformat(),
            today=today.isoformat(),
            view=view,
            month_label=month_label,
            days=days,
            events=[EventOut(**e) for e in selected_events],
        )

    @application.post("/api/events", response_model=EventOut, status_code=201)
    def create_event(payload: EventCreate) -> EventOut:
        _parse_date_or_today(payload.event_date)
        created = db.create_event(
            event_date=payload.event_date,
            title=payload.title,
            event_time=payload.event_time,
            category=payload.category,
        )
        return EventOut(**created)

    @application.patch("/api/events/{event_id}", response_model=EventOut)
    def update_event(event_id: int, payload: EventUpdate) -> EventOut:
        updates = payload.model_dump(exclude_unset=True)
        updated = db.update_event(event_id, updates)
        if not updated:
            raise HTTPException(status_code=404, detail="Событие не найдено")
        return EventOut(**updated)

    @application.delete("/api/events/{event_id}")
    def delete_event(event_id: int) -> dict[str, Any]:
        deleted = db.delete_event(event_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Событие не найдено")
        return {"deleted": True, "id": event_id}

    # ---------- Привычки и их адаптация ----------

    @application.get("/api/habits", response_model=HabitsResponse)
    def get_habits(selected: str | None = Query(default=None, alias="date")) -> HabitsResponse:
        ref_date = _parse_date_or_today(selected)
        habits = db.list_habits()
        all_checkins = db.list_all_checkins()

        checkins_by_habit: dict[int, list[dict[str, Any]]] = {}
        for ck in all_checkins:
            checkins_by_habit.setdefault(ck["habit_id"], []).append(ck)

        habit_models = [
            _build_habit_out(h, checkins_by_habit.get(h["id"], []), ref_date)
            for h in habits
        ]

        # Сортировка для «Фокуса дня»: сначала мягкий режим (2+ пропуска), затем предложения слота
        focus_items = [
            h for h in habit_models
            if h.adaptation.gentle_mode or h.adaptation.suggested_slot is not None
        ]
        focus_items.sort(key=lambda h: (h.adaptation.priority_rank, h.checked_on_date, h.id))

        # Если адаптивных алертов нет — показываем в фокусе до 2 невыполненных привычек
        if not focus_items:
            focus_items = [h for h in habit_models if not h.checked_on_date][:2]

        return HabitsResponse(
            selected_date=ref_date.isoformat(),
            total_count=len(habit_models),
            completed_count=sum(1 for h in habit_models if h.checked_on_date),
            focus_items=focus_items,
            habits=habit_models,
        )

    @application.post("/api/habits", response_model=HabitOut, status_code=201)
    def create_habit(payload: HabitCreate) -> HabitOut:
        created = db.create_habit(
            title=payload.title,
            category=payload.category,
            target_slot=payload.target_slot,
            mini_goal=payload.mini_goal,
        )
        return _build_habit_out(created, [], date.today())

    @application.delete("/api/habits/{habit_id}")
    def delete_habit(habit_id: int) -> dict[str, Any]:
        deleted = db.delete_habit(habit_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Привычка не найдена")
        return {"deleted": True, "id": habit_id}

    @application.post("/api/habits/{habit_id}/checkin", response_model=HabitActionResponse)
    def toggle_habit_checkin(
        habit_id: int,
        payload: HabitCheckinRequest,
    ) -> HabitActionResponse:
        habit = db.get_habit(habit_id)
        if not habit:
            raise HTTPException(status_code=404, detail="Привычка не найдена")

        ref_date = _parse_date_or_today(payload.date)
        before_checkins = db.list_checkins_for_habit(habit_id)
        before_eval = evaluate_habit_adaptation(habit, before_checkins, ref_date)

        actual_slot = payload.actual_slot or infer_time_slot()
        use_mini = payload.is_mini_goal or bool(before_eval["adaptation"]["gentle_mode"])

        added = db.toggle_habit_checkin(
            habit_id=habit_id,
            checkin_date=ref_date.isoformat(),
            actual_slot=actual_slot,
            is_mini_goal=use_mini,
        )

        after_checkins = db.list_checkins_for_habit(habit_id)
        habit_out = _build_habit_out(habit, after_checkins, ref_date)
        after_adapt = habit_out.adaptation

        if added:
            slot_ru = SLOT_LABELS[actual_slot]
            toast_parts = [f"Отмечено: «{habit['title']}» ({slot_ru})"]

            # Логируем восстановление после мягкого режима
            if before_eval["adaptation"]["gentle_mode"]:
                reason = (
                    f"Выполнена мини-цель после {before_eval['adaptation']['missed_streak']} пропусков "
                    f"— привычка вышла из мягкого режима."
                )
                db.add_adaptation_log(
                    domain="habit",
                    action="gentle_recovery",
                    entity_label=habit["title"],
                    changes=[],
                    reason=reason,
                )
                toast_parts.append("мягкий режим закрыт")

            # Логируем срабатывание правила сдвига слота
            if (
                after_adapt.suggested_slot is not None
                and after_adapt.suggested_slot != before_eval["adaptation"]["suggested_slot"]
            ):
                db.add_adaptation_log(
                    domain="habit",
                    action="slot_shift_suggested",
                    entity_label=habit["title"],
                    changes=[],
                    reason=after_adapt.slot_shift_reason or "Рекомендован перенос слота привычки.",
                )
                toast_parts.append(
                    f"предложен перенос слота: {SLOT_LABELS[habit['target_slot']]} → {after_adapt.suggested_slot_label}"
                )

            toast = " · ".join(toast_parts)
        else:
            toast = f"Отметка снята: «{habit['title']}»"

        return HabitActionResponse(habit=habit_out, toast=toast, checked=added)

    @application.post("/api/habits/{habit_id}/slot-suggestion", response_model=HabitActionResponse)
    def handle_slot_suggestion(
        habit_id: int,
        payload: HabitSlotSuggestionRequest,
        selected: str | None = Query(default=None, alias="date"),
    ) -> HabitActionResponse:
        habit = db.get_habit(habit_id)
        if not habit:
            raise HTTPException(status_code=404, detail="Привычка не найдена")

        ref_date = _parse_date_or_today(selected)
        old_slot = habit["target_slot"]

        if payload.decision == "accept":
            updated = db.update_habit_slot(habit_id, payload.suggested_slot)
            assert updated is not None
            reason = (
                f"Пользователь принял адаптацию времени: "
                f"{SLOT_LABELS[old_slot]} → {SLOT_LABELS[payload.suggested_slot]}."
            )
            db.add_adaptation_log(
                domain="habit",
                action="slot_shift_applied",
                entity_label=habit["title"],
                changes=[],
                reason=reason,
            )
            toast = (
                f"Слот привычки «{habit['title']}» обновлён: "
                f"{SLOT_LABELS[old_slot]} → {SLOT_LABELS[payload.suggested_slot]}"
            )
        else:
            updated = db.dismiss_habit_slot_suggestion(habit_id, payload.suggested_slot)
            assert updated is not None
            reason = (
                f"Предложение переноса в слот «{SLOT_LABELS[payload.suggested_slot]}» "
                f"отклонено пользователем (оставлен слот «{SLOT_LABELS[old_slot]}»)."
            )
            db.add_adaptation_log(
                domain="habit",
                action="slot_shift_dismissed",
                entity_label=habit["title"],
                changes=[],
                reason=reason,
            )
            toast = f"Оставлен прежний слот «{SLOT_LABELS[old_slot]}» для «{habit['title']}»"

        checkins = db.list_checkins_for_habit(habit_id)
        habit_out = _build_habit_out(updated, checkins, ref_date)
        return HabitActionResponse(
            habit=habit_out,
            toast=toast,
            checked=habit_out.checked_on_date,
        )

    # ---------- Персональная лента новостей ----------

    @application.get("/api/news", response_model=NewsFeedResponse)
    async def get_news(
        feed_filter: str = Query(default="all", alias="filter"),
        category: str | None = Query(default=None),
    ) -> NewsFeedResponse:
        if db.count_news() == 0:
            ensure_fallback_seeded_sync(db)
        return _build_news_feed_response(db, feed_filter=feed_filter, category=category)

    @application.post("/api/news/refresh", response_model=NewsRefreshResponse)
    async def refresh_news(
        feed_filter: str = Query(default="all", alias="filter"),
        category: str | None = Query(default=None),
    ) -> NewsRefreshResponse:
        summary = await refresh_news_cache(db)
        feed = _build_news_feed_response(db, feed_filter=feed_filter, category=category)
        toast = f"Лента обновлена ({feed.mode_label}): {summary['status_detail']}"
        return NewsRefreshResponse(toast=toast, feed=feed)

    @application.post("/api/news/{item_id}/action", response_model=NewsActionResponse)
    def apply_news_action(
        item_id: str,
        payload: NewsActionRequest,
        feed_filter: str = Query(default="all", alias="filter"),
        category: str | None = Query(default=None),
    ) -> NewsActionResponse:
        item = db.get_news_item(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Новость не найдена")

        all_before = db.list_news_items()
        cat_weights_before, src_weights_before = db.get_weights_maps()
        user_interests = db.get_profile().get("interests", [])
        ranked_before = rank_news_items(
            all_before,
            cat_weights_before,
            src_weights_before,
            include_hidden=False,
            user_interests=user_interests,
        )

        cat_w = cat_weights_before.get(item["category"], INITIAL_WEIGHT)
        src_w = src_weights_before.get(item["source"], INITIAL_WEIGHT)

        signal = evaluate_news_signal(
            item=item,
            action=payload.action,
            category_weight=cat_w,
            source_weight=src_w,
        )

        if not signal.applied:
            feed = _build_news_feed_response(db, feed_filter=feed_filter, category=category)
            return NewsActionResponse(
                item_id=item_id,
                action=signal.effective_action,
                applied=False,
                toast=signal.no_op_message or "Сигнал уже был учтён ранее.",
                feed_effect="Без изменений (повторный сигнал не накручивает вес)",
                changes=[],
                feed=feed,
            )

        db.update_news_flags(item_id, signal.flag_updates)
        for ch in signal.changes:
            db.set_weight(ch["entity_type"], ch["target"], ch["after"])

        all_after = db.list_news_items()
        cat_weights_after, src_weights_after = db.get_weights_maps()
        ranked_after = rank_news_items(
            all_after,
            cat_weights_after,
            src_weights_after,
            include_hidden=False,
            user_interests=user_interests,
        )

        feed_effect = describe_feed_effect(
            item=item,
            effective_action=signal.effective_action,
            ranked_before=ranked_before,
            ranked_after=ranked_after,
        )
        toast = format_news_toast(
            effective_action=signal.effective_action,
            changes=signal.changes,
            feed_effect=feed_effect,
        )

        action_title = NEWS_ACTION_TITLES.get(signal.effective_action, signal.effective_action)
        reason = f"{action_title} · {feed_effect}"
        db.add_adaptation_log(
            domain="news",
            action=signal.effective_action,
            entity_label=item["title"],
            changes=signal.changes,
            reason=reason,
        )

        feed = _build_news_feed_response(db, feed_filter=feed_filter, category=category)
        return NewsActionResponse(
            item_id=item_id,
            action=signal.effective_action,
            applied=True,
            toast=toast,
            feed_effect=feed_effect,
            changes=[AdaptationChangeOut(**c) for c in signal.changes],
            feed=feed,
        )

    # ---------- Профиль пользователя ----------

    @application.get("/api/profile", response_model=ProfileOut)
    def get_profile() -> ProfileOut:
        return _build_profile_out(db.get_profile())

    @application.put("/api/profile", response_model=ProfileUpdateResponse)
    def update_profile(
        payload: ProfileUpdateRequest,
        feed_filter: str = Query(default="all", alias="filter"),
        category: str | None = Query(default=None),
    ) -> ProfileUpdateResponse:
        current = db.get_profile()
        fields_set = payload.model_fields_set

        next_birth_date = current["birth_date"]
        if "birth_date" in fields_set:
            try:
                validated = validate_birth_date(payload.birth_date)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            next_birth_date = validated.isoformat() if validated else None

        next_interests = list(current["interests"])
        interests_changed = False
        added_interests: list[str] = []
        removed_interests: list[str] = []

        if "interests" in fields_set and payload.interests is not None:
            unknown = [i for i in payload.interests if i not in NEWS_CATEGORIES]
            if unknown:
                raise HTTPException(
                    status_code=422,
                    detail=f"Неизвестные категории интересов: {', '.join(unknown)}",
                )
            # Сохраняем порядок NEWS_CATEGORIES без дублей
            next_interests = [c for c in NEWS_CATEGORIES if c in set(payload.interests)]
            if next_interests != current["interests"]:
                interests_changed = True
                added_interests = [c for c in next_interests if c not in current["interests"]]
                removed_interests = [c for c in current["interests"] if c not in next_interests]

        ranked_before: list[dict[str, Any]] = []
        if interests_changed:
            all_news = db.list_news_items()
            cat_w, src_w = db.get_weights_maps()
            ranked_before = rank_news_items(
                all_news,
                cat_w,
                src_w,
                include_hidden=False,
                user_interests=current["interests"],
            )

        saved = db.save_profile(next_birth_date, next_interests)
        profile_out = _build_profile_out(saved)

        feed_effect: str | None = None
        if interests_changed:
            all_news_after = db.list_news_items()
            cat_w_after, src_w_after = db.get_weights_maps()
            ranked_after = rank_news_items(
                all_news_after,
                cat_w_after,
                src_w_after,
                include_hidden=False,
                user_interests=next_interests,
            )
            feed_effect = describe_interests_feed_effect(
                selected_interests=next_interests,
                added=added_interests,
                removed=removed_interests,
                ranked_before=ranked_before,
                ranked_after=ranked_after,
            )
            db.add_adaptation_log(
                domain="profile",
                action="interests_updated",
                entity_label=", ".join(next_interests) if next_interests else "Без выбранных тем",
                changes=[],
                reason=f"Обновлены интересы профиля · {feed_effect}",
            )
            toast = f"Интересы профиля сохранены · {feed_effect}"
        elif "birth_date" in fields_set:
            if profile_out.zodiac and profile_out.age_label:
                toast = (
                    f"Профиль обновлён: {profile_out.age_label}, "
                    f"{profile_out.zodiac.name} {profile_out.zodiac.symbol}"
                )
            else:
                toast = "Дата рождения очищена"
        else:
            toast = "Профиль сохранён"

        feed = _build_news_feed_response(db, feed_filter=feed_filter, category=category)
        return ProfileUpdateResponse(
            profile=profile_out,
            toast=toast,
            feed_effect=feed_effect,
            feed=feed,
        )

    # ---------- Развлечения дня ----------

    @application.get("/api/entertainment", response_model=EntertainmentResponse)
    def get_entertainment(
        selected: str | None = Query(default=None, alias="date"),
    ) -> EntertainmentResponse:
        ref_date = _parse_date_or_today(selected)
        profile_out = _build_profile_out(db.get_profile())
        zodiac_dict = profile_out.zodiac.model_dump() if profile_out.zodiac else None

        daily = get_daily_horoscope_and_affirmation(ref_date, zodiac_dict)
        tarot_row = db.get_tarot_draw(ref_date.isoformat())

        return EntertainmentResponse(
            selected_date=ref_date.isoformat(),
            disclaimer=ENTERTAINMENT_DISCLAIMER,
            affirmation=daily["affirmation"],
            horoscope=daily["horoscope"],
            mood=daily["mood"],
            zodiac=profile_out.zodiac,
            requires_birth_date=daily["requires_birth_date"],
            tarot_rule_text=TAROT_RULE_TEXT,
            tarot_card=_build_tarot_card_out(tarot_row),
            dice=_build_dice_state(db),
        )

    @application.post("/api/entertainment/tarot", response_model=TarotDrawResponse)
    def draw_daily_tarot(payload: TarotDrawRequest) -> TarotDrawResponse:
        ref_date = _parse_date_or_today(payload.date)
        iso = ref_date.isoformat()
        existing = db.get_tarot_draw(iso)

        if existing and not payload.redraw:
            card_out = _build_tarot_card_out(existing)
            assert card_out is not None
            return TarotDrawResponse(
                card=card_out,
                already_drawn=True,
                toast=f"Карта на {iso} уже зафиксирована: {card_out.roman}. {card_out.name}",
            )

        exclude_id = existing["card_id"] if existing else None
        next_count = int(existing["draw_count"]) + 1 if existing else 1
        drawn = draw_tarot_card(exclude_card_id=exclude_id)
        saved_row = db.save_tarot_draw(iso, drawn["id"], payload.slot, next_count)
        card_out = _build_tarot_card_out(saved_row)
        assert card_out is not None

        verb = "Вытянута новая карта" if payload.redraw and existing else "Карта дня"
        return TarotDrawResponse(
            card=card_out,
            already_drawn=False,
            toast=f"{verb}: {card_out.roman}. {card_out.name} — {card_out.theme}",
        )

    @application.post("/api/entertainment/dice", response_model=DiceRollResponse)
    def roll_virtual_dice() -> DiceRollResponse:
        rolled = roll_dice()
        saved = db.add_dice_roll(rolled["value"])
        roll_out = DiceRollOut(
            id=int(saved["id"]),
            value=rolled["value"],
            message=rolled["message"],
            rolled_at=saved["rolled_at"],
        )
        dice_state = _build_dice_state(db)
        return DiceRollResponse(
            roll=roll_out,
            dice=dice_state,
            toast=f"Выпало {roll_out.value} на кубике d6",
        )

    # ---------- Панель адаптации и сбросы ----------

    @application.get("/api/adaptation/state", response_model=AdaptationStateResponse)
    def get_adaptation_state() -> AdaptationStateResponse:
        cat_weights, src_weights = db.list_weights()
        logs = db.list_adaptation_logs(limit=40)
        signals_count = db.count_adaptation_logs()

        today = date.today()
        habits = db.list_habits()
        all_checkins = db.list_all_checkins()
        checkins_by_habit: dict[int, list[dict[str, Any]]] = {}
        for ck in all_checkins:
            checkins_by_habit.setdefault(ck["habit_id"], []).append(ck)

        habit_summaries: list[HabitAdaptationSummaryOut] = []
        for h in habits:
            ev = evaluate_habit_adaptation(h, checkins_by_habit.get(h["id"], []), today)
            ad = ev["adaptation"]
            habit_summaries.append(
                HabitAdaptationSummaryOut(
                    habit_id=h["id"],
                    title=h["title"],
                    target_slot_label=SLOT_LABELS[h["target_slot"]],
                    missed_streak=ad["missed_streak"],
                    gentle_mode=ad["gentle_mode"],
                    gentle_reason=ad["gentle_reason"],
                    suggested_slot=ad["suggested_slot"],
                    suggested_slot_label=ad["suggested_slot_label"],
                    slot_shift_reason=ad["slot_shift_reason"],
                )
            )

        return AdaptationStateResponse(
            clamp_min=MIN_WEIGHT,
            clamp_max=MAX_WEIGHT,
            initial_weight=INITIAL_WEIGHT,
            category_weights=[WeightItemOut(**w) for w in cat_weights],
            source_weights=[WeightItemOut(**w) for w in src_weights],
            habit_adaptations=habit_summaries,
            logs=[AdaptationLogOut(**log) for log in logs],
            signals_count=signals_count,
        )

    @application.post("/api/adaptation/reset", response_model=ResetResponse)
    def reset_adaptation() -> ResetResponse:
        db.reset_adaptation()
        return ResetResponse(
            status="ok",
            toast=(
                "Адаптация сброшена: веса новостей возвращены к 1.00, скрытия и журнал очищены "
                "(профиль, события и история привычек сохранены)."
            ),
        )

    @application.post("/api/system/reset-demo", response_model=ResetResponse)
    async def reset_demo_data() -> ResetResponse:
        db.reset_demo_data()
        if application.state.auto_fetch_rss and not settings.offline_mode:
            await refresh_news_cache(db)
        else:
            ensure_fallback_seeded_sync(db)
        return ResetResponse(
            status="ok",
            toast="Демо-данные полностью восстановлены к исходному состоянию.",
        )

    return application


app = create_app()

