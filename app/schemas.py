"""Pydantic v2 схемы для REST API."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator


TimeSlot = Literal["morning", "afternoon", "evening"]
NewsActionType = Literal["like", "bookmark", "read", "hide"]
CalendarViewType = Literal["week", "month"]


# ---------- Календарь и события ----------


class EventCreate(BaseModel):
    event_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    title: str = Field(..., min_length=1, max_length=140)
    event_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    category: str = Field(default="Работа", min_length=1, max_length=40)

    @field_validator("title", "category", mode="before")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("event_time", mode="before")
    @classmethod
    def empty_time_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=140)
    event_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    category: str | None = Field(default=None, min_length=1, max_length=40)
    is_completed: bool | None = None


class EventOut(BaseModel):
    id: int
    event_date: str
    title: str
    event_time: str | None
    category: str
    is_completed: bool
    created_at: str


class CalendarDaySummary(BaseModel):
    date: str
    day_number: int
    weekday: int
    is_today: bool
    is_selected: bool
    in_current_month: bool
    events_count: int
    completed_events_count: int
    checkins_count: int


class CalendarResponse(BaseModel):
    selected_date: str
    today: str
    view: CalendarViewType
    month_label: str
    days: list[CalendarDaySummary]
    events: list[EventOut]


# ---------- Привычки ----------


class HabitCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    category: str = Field(default="Продуктивность", min_length=1, max_length=40)
    target_slot: TimeSlot = "morning"
    mini_goal: str = Field(default="5 минут в облегчённом темпе", min_length=1, max_length=140)

    @field_validator("title", "category", "mini_goal", mode="before")
    @classmethod
    def strip_fields(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class HabitCheckinRequest(BaseModel):
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    actual_slot: TimeSlot | None = None
    is_mini_goal: bool = False


class HabitSlotSuggestionRequest(BaseModel):
    decision: Literal["accept", "dismiss"]
    suggested_slot: TimeSlot


class HabitAdaptationInfo(BaseModel):
    gentle_mode: bool
    missed_streak: int
    gentle_reason: str | None = None
    suggested_slot: TimeSlot | None = None
    suggested_slot_label: str | None = None
    slot_shift_count: int = 0
    slot_shift_reason: str | None = None
    priority_rank: int


class HabitOut(BaseModel):
    id: int
    title: str
    category: str
    target_slot: TimeSlot
    target_slot_label: str
    mini_goal: str
    streak: int
    checked_on_date: bool
    checkin_slot_on_date: TimeSlot | None
    checkin_slot_label_on_date: str | None
    is_mini_goal_on_date: bool
    adaptation: HabitAdaptationInfo


class HabitsResponse(BaseModel):
    selected_date: str
    total_count: int
    completed_count: int
    focus_items: list[HabitOut]
    habits: list[HabitOut]


class HabitActionResponse(BaseModel):
    habit: HabitOut
    toast: str
    checked: bool


# ---------- Новости ----------


class NewsActionRequest(BaseModel):
    action: NewsActionType


class NewsExplanation(BaseModel):
    recency_score: float
    category_weight: float
    source_weight: float
    interest_multiplier: float = 1.0
    interest_matched: bool = False
    formula_text: str
    summary_text: str


class NewsItemOut(BaseModel):
    id: str
    title: str
    summary: str
    url: str
    category: str
    source: str
    published_at: str
    age_label: str
    origin: Literal["rss", "fallback"]
    is_liked: bool
    is_bookmarked: bool
    is_read: bool
    is_hidden: bool
    score: float
    rank: int
    explanation: NewsExplanation


class NewsFeedResponse(BaseModel):
    mode: Literal["rss", "partial_rss", "fallback"]
    mode_label: str
    status_detail: str
    last_updated: str | None
    total_visible: int
    hidden_count: int
    bookmarked_count: int
    categories: list[str]
    items: list[NewsItemOut]


class AdaptationChangeOut(BaseModel):
    entity_type: str
    target: str
    before: float
    after: float
    delta: float


class NewsActionResponse(BaseModel):
    item_id: str
    action: str
    applied: bool
    toast: str
    feed_effect: str
    changes: list[AdaptationChangeOut]
    feed: NewsFeedResponse


class NewsRefreshResponse(BaseModel):
    toast: str
    feed: NewsFeedResponse


# ---------- Панель адаптации ----------


class WeightItemOut(BaseModel):
    entity_type: Literal["category", "source"]
    entity_name: str
    initial_weight: float
    current_weight: float
    delta: float
    updated_at: str


class AdaptationLogOut(BaseModel):
    id: int
    created_at: str
    domain: Literal["news", "habit", "profile", "system"]
    action: str
    entity_label: str
    changes: list[AdaptationChangeOut]
    reason: str


class HabitAdaptationSummaryOut(BaseModel):
    habit_id: int
    title: str
    target_slot_label: str
    missed_streak: int
    gentle_mode: bool
    gentle_reason: str | None
    suggested_slot: TimeSlot | None
    suggested_slot_label: str | None
    slot_shift_reason: str | None


class AdaptationStateResponse(BaseModel):
    clamp_min: float
    clamp_max: float
    initial_weight: float
    category_weights: list[WeightItemOut]
    source_weights: list[WeightItemOut]
    habit_adaptations: list[HabitAdaptationSummaryOut]
    logs: list[AdaptationLogOut]
    signals_count: int


class ResetResponse(BaseModel):
    status: str
    toast: str


# ---------- Профиль пользователя ----------


class ZodiacOut(BaseModel):
    key: str
    name: str
    symbol: str
    date_range: str
    element: str


class ProfileOut(BaseModel):
    birth_date: str | None
    age: int | None
    age_label: str | None
    zodiac: ZodiacOut | None
    interests: list[str]
    available_interests: list[str]
    interest_boost_multiplier: float
    updated_at: str | None


class ProfileUpdateRequest(BaseModel):
    birth_date: str | None = None
    interests: list[str] | None = None


class ProfileUpdateResponse(BaseModel):
    profile: ProfileOut
    toast: str
    feed_effect: str | None = None
    feed: NewsFeedResponse


# ---------- Развлечения дня ----------


class TarotCardOut(BaseModel):
    id: str
    roman: str
    name: str
    theme: str
    meaning: str
    advice: str
    slot: int
    draw_date: str
    draw_count: int
    drawn_at: str


class TarotDrawRequest(BaseModel):
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot: int = Field(default=1, ge=1, le=3)
    redraw: bool = False


class TarotDrawResponse(BaseModel):
    card: TarotCardOut
    already_drawn: bool
    toast: str


class DiceRollOut(BaseModel):
    id: int
    value: int = Field(..., ge=1, le=6)
    message: str
    rolled_at: str


class DiceStateOut(BaseModel):
    last_roll: DiceRollOut | None
    history: list[DiceRollOut]
    total_rolls: int
    rule_text: str


class DiceRollResponse(BaseModel):
    roll: DiceRollOut
    dice: DiceStateOut
    toast: str


class EntertainmentResponse(BaseModel):
    selected_date: str
    disclaimer: str
    affirmation: str
    horoscope: str | None
    mood: str | None
    zodiac: ZodiacOut | None
    requires_birth_date: bool
    tarot_rule_text: str
    tarot_card: TarotCardOut | None
    dice: DiceStateOut


