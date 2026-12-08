/**
 * Модуль мини-календаря (неделя / месяц) и задач дня.
 */

import { apiRequest, escapeHtml, formatRussianDate, shiftIsoDate, showToast } from "./api.js";

export function createCalendarModule(state, callbacks) {
  const gridEl = document.getElementById("cal-grid");
  const monthLabelEl = document.getElementById("cal-month-label");
  const selectedLabelEl = document.getElementById("calendar-selected-label");
  const eventsListEl = document.getElementById("event-list");
  const eventsCounterEl = document.getElementById("events-counter");
  const eventFormEl = document.getElementById("event-form");
  const titleInputEl = document.getElementById("event-title-input");
  const timeInputEl = document.getElementById("event-time-input");
  const categoryInputEl = document.getElementById("event-category-input");

  const viewButtons = document.querySelectorAll("[data-cal-view]");
  const prevBtn = document.getElementById("cal-prev");
  const nextBtn = document.getElementById("cal-next");

  async function load() {
    const params = new URLSearchParams({
      view: state.calendarView,
    });
    if (state.selectedDate) {
      params.set("date", state.selectedDate);
    }

    const data = await apiRequest(`/api/calendar?${params.toString()}`);
    state.selectedDate = data.selected_date;
    state.today = data.today;
    render(data);
    return data;
  }

  function render(data) {
    monthLabelEl.textContent = data.month_label;
    selectedLabelEl.textContent = formatRussianDate(data.selected_date);

    viewButtons.forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.calView === state.calendarView);
    });

    gridEl.innerHTML = data.days
      .map((day) => {
        const classes = ["cal-day"];
        if (!day.in_current_month && state.calendarView === "month") classes.push("is-outside");
        if (day.is_today) classes.push("is-today");
        if (day.is_selected) classes.push("is-selected");

        const dots = [];
        if (day.events_count > 0) {
          dots.push('<span class="cal-dot cal-dot-event" title="Есть события"></span>');
        }
        if (day.checkins_count > 0) {
          dots.push('<span class="cal-dot cal-dot-habit" title="Есть чек-ины привычек"></span>');
        }

        return `
          <button type="button" class="${classes.join(" ")}" data-select-date="${day.date}">
            <span class="cal-day-num">${day.day_number}</span>
            <span class="cal-dots">${dots.join("")}</span>
          </button>
        `;
      })
      .join("");

    renderEvents(data.events);
  }

  function renderEvents(events) {
    const completed = events.filter((e) => e.is_completed).length;
    eventsCounterEl.textContent = events.length
      ? `${completed}/${events.length} выполнено`
      : "0 событий";

    if (!events.length) {
      eventsListEl.innerHTML =
        '<li class="empty-state">На эту дату событий нет — добавьте задачу ниже.</li>';
      return;
    }

    eventsListEl.innerHTML = events
      .map(
        (ev) => `
          <li class="event-item${ev.is_completed ? " is-done" : ""}" data-event-id="${ev.id}">
            <button
              type="button"
              class="event-check"
              data-action="toggle-event"
              data-id="${ev.id}"
              data-done="${ev.is_completed ? "1" : "0"}"
              aria-label="Отметить выполненным"
            >${ev.is_completed ? "✓" : ""}</button>
            <div class="event-body">
              <div class="event-title">${escapeHtml(ev.title)}</div>
              <div class="event-meta">
                ${ev.event_time ? `<span class="mono">${escapeHtml(ev.event_time)}</span>` : ""}
                <span class="pill">${escapeHtml(ev.category)}</span>
              </div>
            </div>
            <button
              type="button"
              class="delete-btn"
              data-action="delete-event"
              data-id="${ev.id}"
              title="Удалить событие"
              aria-label="Удалить событие"
            >✕</button>
          </li>
        `
      )
      .join("");
  }

  // Навигация по датам и переключение режима неделя/месяц
  gridEl.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-select-date]");
    if (!btn) return;
    state.selectedDate = btn.dataset.selectDate;
    await callbacks.onDateChanged();
  });

  viewButtons.forEach((btn) => {
    btn.addEventListener("click", async () => {
      const nextView = btn.dataset.calView;
      if (nextView === state.calendarView) return;
      state.calendarView = nextView;
      await load();
    });
  });

  prevBtn.addEventListener("click", async () => {
    const step = state.calendarView === "month" ? -28 : -7;
    state.selectedDate = shiftIsoDate(state.selectedDate || state.today, step);
    await callbacks.onDateChanged();
  });

  nextBtn.addEventListener("click", async () => {
    const step = state.calendarView === "month" ? 28 : 7;
    state.selectedDate = shiftIsoDate(state.selectedDate || state.today, step);
    await callbacks.onDateChanged();
  });

  // Добавление события
  eventFormEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    const title = titleInputEl.value.trim();
    if (!title) return;

    try {
      await apiRequest("/api/events", {
        method: "POST",
        body: JSON.stringify({
          event_date: state.selectedDate,
          title,
          event_time: timeInputEl.value || null,
          category: categoryInputEl.value,
        }),
      });
      titleInputEl.value = "";
      timeInputEl.value = "";
      showToast(`Событие добавлено на ${state.selectedDate}`, "positive");
      await load();
    } catch (err) {
      showToast(err.message, "negative");
    }
  });

  // Выполнение / удаление события
  eventsListEl.addEventListener("click", async (event) => {
    const toggleBtn = event.target.closest('[data-action="toggle-event"]');
    if (toggleBtn) {
      const id = Number(toggleBtn.dataset.id);
      const nextCompleted = toggleBtn.dataset.done !== "1";
      try {
        await apiRequest(`/api/events/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_completed: nextCompleted }),
        });
        showToast(nextCompleted ? "Задача отмечена выполненной" : "Задача возвращена в работу");
        await load();
      } catch (err) {
        showToast(err.message, "negative");
      }
      return;
    }

    const delBtn = event.target.closest('[data-action="delete-event"]');
    if (delBtn) {
      const id = Number(delBtn.dataset.id);
      try {
        await apiRequest(`/api/events/${id}`, { method: "DELETE" });
        showToast("Событие удалено");
        await load();
      } catch (err) {
        showToast(err.message, "negative");
      }
    }
  });

  return { load };
}

