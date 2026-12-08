/**
 * Модуль привычек, ежедневных чек-инов, блока «Фокус дня» и адаптации слотов.
 */

import { apiRequest, escapeHtml, showToast } from "./api.js";

export function createHabitsModule(state, callbacks) {
  const progressEl = document.getElementById("habits-progress-label");
  const dateHintEl = document.getElementById("habits-date-hint");
  const focusListEl = document.getElementById("focus-list");
  const habitListEl = document.getElementById("habit-list");
  const slotSimSelectEl = document.getElementById("checkin-slot-select");

  const toggleFormBtn = document.getElementById("btn-toggle-habit-form");
  const cancelFormBtn = document.getElementById("btn-cancel-habit-form");
  const habitFormEl = document.getElementById("habit-form");
  const titleInputEl = document.getElementById("habit-title-input");
  const categoryInputEl = document.getElementById("habit-category-input");
  const slotInputEl = document.getElementById("habit-slot-input");
  const miniGoalInputEl = document.getElementById("habit-mini-goal-input");

  async function load() {
    const params = new URLSearchParams();
    if (state.selectedDate) params.set("date", state.selectedDate);
    const data = await apiRequest(`/api/habits?${params.toString()}`);
    render(data);
    return data;
  }

  function getSelectedActualSlot() {
    const value = slotSimSelectEl.value;
    return value === "auto" ? null : value;
  }

  function render(data) {
    progressEl.textContent = `Выполнено за день: ${data.completed_count} / ${data.total_count}`;
    dateHintEl.textContent = data.selected_date;

    renderFocus(data.focus_items);
    renderHabits(data.habits);
  }

  function renderFocus(focusItems) {
    if (!focusItems.length) {
      focusListEl.innerHTML =
        '<div class="empty-state">Все привычки на выбранный день выполнены.</div>';
      return;
    }

    focusListEl.innerHTML = focusItems
      .map((habit) => {
        const ad = habit.adaptation;
        const cardClass = ad.gentle_mode
          ? "focus-card is-gentle"
          : ad.suggested_slot
          ? "focus-card is-slot-shift"
          : "focus-card";

        const badge = ad.gentle_mode
          ? `<span class="pill pill-warning">Мягкий режим · ${ad.missed_streak} проп.</span>`
          : ad.suggested_slot
          ? `<span class="pill pill-positive">Сдвиг слота → ${escapeHtml(ad.suggested_slot_label)}</span>`
          : `<span class="pill">${escapeHtml(habit.target_slot_label)}</span>`;

        const reasonText =
          ad.gentle_reason ||
          ad.slot_shift_reason ||
          `Целевой слот: ${habit.target_slot_label}. Поддержите текущую серию.`;

        const miniGoalHtml = ad.gentle_mode
          ? `<div class="focus-mini-goal"><strong>Мини-цель:</strong> ${escapeHtml(habit.mini_goal)}</div>`
          : "";

        const actions = [];
        if (ad.gentle_mode && !habit.checked_on_date) {
          actions.push(`
            <button
              type="button"
              class="btn btn-primary btn-xs"
              data-habit-action="checkin-mini"
              data-id="${habit.id}"
            >Выполнить мини-цель</button>
          `);
        }
        if (ad.suggested_slot) {
          actions.push(`
            <button
              type="button"
              class="btn btn-primary btn-xs"
              data-habit-action="accept-slot"
              data-id="${habit.id}"
              data-slot="${ad.suggested_slot}"
            >Перенести на «${escapeHtml(ad.suggested_slot_label)}»</button>
            <button
              type="button"
              class="btn btn-ghost btn-xs"
              data-habit-action="dismiss-slot"
              data-id="${habit.id}"
              data-slot="${ad.suggested_slot}"
            >Оставить «${escapeHtml(habit.target_slot_label)}»</button>
          `);
        }

        return `
          <div class="${cardClass}">
            <div class="focus-card-top">
              <span class="focus-card-title">${escapeHtml(habit.title)}</span>
              ${badge}
            </div>
            <p class="focus-reason">${escapeHtml(reasonText)}</p>
            ${miniGoalHtml}
            ${actions.length ? `<div class="focus-actions">${actions.join("")}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  function renderHabits(habits) {
    if (!habits.length) {
      habitListEl.innerHTML =
        '<li class="empty-state">Привычек пока нет — добавьте первую выше.</li>';
      return;
    }

    habitListEl.innerHTML = habits
      .map((habit) => {
        const ad = habit.adaptation;
        const streakPill =
          habit.streak > 0
            ? `<span class="pill pill-positive mono">Серия: ${habit.streak} дн.</span>`
            : `<span class="pill mono">Серия: 0 дн.</span>`;

        const actualSlotInfo =
          habit.checked_on_date && habit.checkin_slot_label_on_date
            ? `<span class="pill">Отмечено: ${escapeHtml(habit.checkin_slot_label_on_date)}${
                habit.is_mini_goal_on_date ? " (мини-цель)" : ""
              }</span>`
            : "";

        const gentleBadge = ad.gentle_mode
          ? `<span class="pill pill-warning">Мягкий режим</span>`
          : "";

        return `
          <li class="habit-item${habit.checked_on_date ? " is-checked" : ""}">
            <button
              type="button"
              class="habit-check-btn"
              data-habit-action="toggle-checkin"
              data-id="${habit.id}"
              aria-label="Отметить привычку"
            >${habit.checked_on_date ? "✓" : ""}</button>
            <div class="habit-body">
              <div class="habit-title-row">
                <span class="habit-title">${escapeHtml(habit.title)}</span>
                <button
                  type="button"
                  class="delete-btn"
                  data-habit-action="delete-habit"
                  data-id="${habit.id}"
                  title="Удалить привычку"
                  aria-label="Удалить привычку"
                >✕</button>
              </div>
              <div class="habit-tags">
                <span class="pill">${escapeHtml(habit.category)}</span>
                <span class="pill">Слот: ${escapeHtml(habit.target_slot_label)}</span>
                ${streakPill}
                ${actualSlotInfo}
                ${gentleBadge}
              </div>
            </div>
          </li>
        `;
      })
      .join("");
  }

  async function performCheckin(habitId, isMiniGoal = false) {
    try {
      const res = await apiRequest(`/api/habits/${habitId}/checkin`, {
        method: "POST",
        body: JSON.stringify({
          date: state.selectedDate,
          actual_slot: getSelectedActualSlot(),
          is_mini_goal: isMiniGoal,
        }),
      });
      showToast(res.toast, res.checked ? "positive" : "default");
      await callbacks.onHabitsMutated();
    } catch (err) {
      showToast(err.message, "negative");
    }
  }

  async function handleSlotDecision(habitId, decision, suggestedSlot) {
    try {
      const params = new URLSearchParams({ date: state.selectedDate });
      const res = await apiRequest(`/api/habits/${habitId}/slot-suggestion?${params.toString()}`, {
        method: "POST",
        body: JSON.stringify({ decision, suggested_slot: suggestedSlot }),
      });
      showToast(res.toast, decision === "accept" ? "positive" : "default");
      await callbacks.onHabitsMutated();
    } catch (err) {
      showToast(err.message, "negative");
    }
  }

  // Обработчики кликов в блоке «Фокус дня» и списке привычек
  const handleContainerClick = async (event) => {
    const btn = event.target.closest("[data-habit-action]");
    if (!btn) return;
    const action = btn.dataset.habitAction;
    const id = Number(btn.dataset.id);

    if (action === "toggle-checkin") {
      await performCheckin(id, false);
    } else if (action === "checkin-mini") {
      await performCheckin(id, true);
    } else if (action === "accept-slot") {
      await handleSlotDecision(id, "accept", btn.dataset.slot);
    } else if (action === "dismiss-slot") {
      await handleSlotDecision(id, "dismiss", btn.dataset.slot);
    } else if (action === "delete-habit") {
      try {
        await apiRequest(`/api/habits/${id}`, { method: "DELETE" });
        showToast("Привычка удалена");
        await callbacks.onHabitsMutated();
      } catch (err) {
        showToast(err.message, "negative");
      }
    }
  };

  focusListEl.addEventListener("click", handleContainerClick);
  habitListEl.addEventListener("click", handleContainerClick);

  toggleFormBtn.addEventListener("click", () => {
    habitFormEl.classList.toggle("is-hidden");
    if (!habitFormEl.classList.contains("is-hidden")) {
      titleInputEl.focus();
    }
  });

  cancelFormBtn.addEventListener("click", () => {
    habitFormEl.classList.add("is-hidden");
  });

  habitFormEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    const title = titleInputEl.value.trim();
    if (!title) return;
    try {
      await apiRequest("/api/habits", {
        method: "POST",
        body: JSON.stringify({
          title,
          category: categoryInputEl.value.trim() || "Продуктивность",
          target_slot: slotInputEl.value,
          mini_goal: miniGoalInputEl.value.trim() || "5 минут в облегчённом темпе",
        }),
      });
      titleInputEl.value = "";
      miniGoalInputEl.value = "";
      habitFormEl.classList.add("is-hidden");
      showToast(`Привычка «${title}» добавлена`, "positive");
      await callbacks.onHabitsMutated();
    } catch (err) {
      showToast(err.message, "negative");
    }
  });

  return { load };
}

