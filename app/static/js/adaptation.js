/**
 * Модуль панели «Адаптация и состояние»: таблица/график весов, журнал сигналов и сброс.
 */

import { apiRequest, escapeHtml, formatLogTime, showToast } from "./api.js";

const DOMAIN_LABELS = {
  news: "Новости",
  habit: "Привычки",
  profile: "Профиль",
  system: "Система",
};

const ACTION_LABELS = {
  like: "Полезно",
  unlike: "Снятие «Полезно»",
  bookmark: "В закладки",
  unbookmark: "Из закладок",
  read: "Прочитано",
  hide: "Скрыть",
  interests_updated: "Интересы профиля",
  gentle_recovery: "Выход из мягкого режима",
  slot_shift_suggested: "Предложен сдвиг слота",
  slot_shift_applied: "Слот обновлён",
  slot_shift_dismissed: "Сдвиг отклонён",
};

export function createAdaptationModule(state, callbacks) {
  const counterEl = document.getElementById("signals-counter");
  const clampLabelEl = document.getElementById("clamp-range-label");
  const catWeightsEl = document.getElementById("category-weights-list");
  const srcWeightsEl = document.getElementById("source-weights-list");
  const habitAdaptEl = document.getElementById("habit-adaptations-list");
  const logListEl = document.getElementById("adaptation-log-list");
  const logCountEl = document.getElementById("log-count-label");

  const resetAdaptBtn = document.getElementById("btn-reset-adaptation");
  const resetDemoBtn = document.getElementById("btn-reset-demo");

  let demoConfirmArmed = false;
  let demoConfirmTimer = null;

  async function load() {
    const data = await apiRequest("/api/adaptation/state");
    render(data);
    return data;
  }

  function renderWeightRows(items, clampMin, clampMax) {
    const span = clampMax - clampMin || 1;
    return items
      .map((w) => {
        const pct = Math.max(2, Math.min(100, ((w.current_weight - clampMin) / span) * 100));
        const deltaStr =
          w.delta > 0 ? `+${w.delta.toFixed(2)}` : w.delta < 0 ? w.delta.toFixed(2) : "0.00";
        const deltaClass =
          w.delta > 0 ? "delta-pos" : w.delta < 0 ? "delta-neg" : "delta-zero";
        const fillClass =
          w.delta > 0 ? "weight-bar-fill is-pos" : w.delta < 0 ? "weight-bar-fill is-neg" : "weight-bar-fill";

        return `
          <div class="weight-row">
            <div class="weight-row-top">
              <span class="weight-name">${escapeHtml(w.entity_name)}</span>
              <span class="weight-values">
                <span class="mono-muted">${w.initial_weight.toFixed(2)} →</span>
                <strong>${w.current_weight.toFixed(2)}</strong>
                <span class="${deltaClass}">(${deltaStr})</span>
              </span>
            </div>
            <div class="weight-bar-track" title="Начальный вес 1.00, текущий ${w.current_weight.toFixed(2)}">
              <div class="weight-bar-baseline" title="Базовый вес 1.00"></div>
              <div class="${fillClass}" style="width: ${pct.toFixed(1)}%"></div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderHabitAdaptations(items) {
    if (!items.length) {
      habitAdaptEl.innerHTML = '<div class="empty-state">Привычек нет.</div>';
      return;
    }

    habitAdaptEl.innerHTML = items
      .map((item) => {
        const pills = [`<span class="pill">Слот: ${escapeHtml(item.target_slot_label)}</span>`];
        if (item.gentle_mode) {
          pills.push(
            `<span class="pill pill-warning">Мягкий режим · ${item.missed_streak} проп.</span>`
          );
        } else if (item.missed_streak > 0) {
          pills.push(`<span class="pill">Пропусков: ${item.missed_streak}</span>`);
        } else {
          pills.push('<span class="pill pill-positive">Ритм стабильный</span>');
        }

        if (item.suggested_slot) {
          pills.push(
            `<span class="pill pill-positive">Рекомендация: ${escapeHtml(item.suggested_slot_label)}</span>`
          );
        }

        const note =
          item.gentle_reason ||
          item.slot_shift_reason ||
          "Отклонений по пропускам и времени выполнения нет.";

        const actions = item.suggested_slot
          ? `
            <div class="focus-actions" style="margin-top: 8px;">
              <button
                type="button"
                class="btn btn-primary btn-xs"
                data-adapt-slot="accept"
                data-habit-id="${item.habit_id}"
                data-slot="${item.suggested_slot}"
              >Применить «${escapeHtml(item.suggested_slot_label)}»</button>
              <button
                type="button"
                class="btn btn-ghost btn-xs"
                data-adapt-slot="dismiss"
                data-habit-id="${item.habit_id}"
                data-slot="${item.suggested_slot}"
              >Оставить</button>
            </div>
          `
          : "";

        return `
          <div class="habit-adapt-card">
            <div class="habit-adapt-title">${escapeHtml(item.title)}</div>
            <div class="habit-adapt-meta">${pills.join("")}</div>
            <p class="habit-adapt-note">${escapeHtml(note)}</p>
            ${actions}
          </div>
        `;
      })
      .join("");
  }

  function renderLogs(logs) {
    logCountEl.textContent = `${logs.length} записей`;
    if (!logs.length) {
      logListEl.innerHTML =
        '<div class="empty-state">Журнал сигналов пуст. Поставьте «Полезно», скройте новость или отметьте привычку — изменения сразу появятся здесь.</div>';
      return;
    }

    logListEl.innerHTML = logs
      .map((entry) => {
        const domainLabel = DOMAIN_LABELS[entry.domain] || entry.domain;
        const actionLabel = ACTION_LABELS[entry.action] || entry.action;

        const changeBadges = (entry.changes || [])
          .map((ch) => {
            const cls = ch.delta > 0 ? "pill-positive" : ch.delta < 0 ? "pill-negative" : "";
            const sign = ch.delta > 0 ? "+" : "";
            return `<span class="pill ${cls} mono">${escapeHtml(ch.target)}: ${ch.before.toFixed(
              2
            )} → ${ch.after.toFixed(2)} (${sign}${ch.delta.toFixed(2)})</span>`;
          })
          .join("");

        return `
          <div class="log-item">
            <span class="log-time">${formatLogTime(entry.created_at)}</span>
            <div>
              <div class="log-head">
                <span class="pill">${escapeHtml(domainLabel)}</span>
                <span class="pill pill-accent">${escapeHtml(actionLabel)}</span>
                <span class="log-entity">${escapeHtml(entry.entity_label)}</span>
              </div>
              ${changeBadges ? `<div class="log-changes">${changeBadges}</div>` : ""}
              <p class="log-reason">${escapeHtml(entry.reason)}</p>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function render(data) {
    counterEl.textContent = String(data.signals_count);
    clampLabelEl.textContent = `[${data.clamp_min.toFixed(2)}, ${data.clamp_max.toFixed(2)}]`;
    catWeightsEl.innerHTML = renderWeightRows(data.category_weights, data.clamp_min, data.clamp_max);
    srcWeightsEl.innerHTML = renderWeightRows(data.source_weights, data.clamp_min, data.clamp_max);
    renderHabitAdaptations(data.habit_adaptations);
    renderLogs(data.logs);
  }

  // Прямое принятие/отклонение сдвига слота из панели адаптации
  habitAdaptEl.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-adapt-slot]");
    if (!btn) return;
    const habitId = Number(btn.dataset.habitId);
    const decision = btn.dataset.adaptSlot;
    const suggestedSlot = btn.dataset.slot;
    try {
      const res = await apiRequest(`/api/habits/${habitId}/slot-suggestion`, {
        method: "POST",
        body: JSON.stringify({ decision, suggested_slot: suggestedSlot }),
      });
      showToast(res.toast, decision === "accept" ? "positive" : "default");
      await callbacks.onSystemReset();
    } catch (err) {
      showToast(err.message, "negative");
    }
  });

  // Кнопка 1: «Сбросить адаптацию»
  resetAdaptBtn.addEventListener("click", async () => {
    resetAdaptBtn.disabled = true;
    try {
      const res = await apiRequest("/api/adaptation/reset", { method: "POST" });
      showToast(res.toast, "positive");
      await callbacks.onSystemReset();
    } catch (err) {
      showToast(err.message, "negative");
    } finally {
      resetAdaptBtn.disabled = false;
    }
  });

  // Кнопка 2: «Сбросить демо-данные» (двухшаговое подтверждение без блокирующего alert)
  resetDemoBtn.addEventListener("click", async () => {
    if (!demoConfirmArmed) {
      demoConfirmArmed = true;
      resetDemoBtn.textContent = "Подтвердить полный сброс?";
      demoConfirmTimer = window.setTimeout(() => {
        demoConfirmArmed = false;
        resetDemoBtn.textContent = "Сбросить демо-данные";
      }, 4500);
      return;
    }

    if (demoConfirmTimer) window.clearTimeout(demoConfirmTimer);
    demoConfirmArmed = false;
    resetDemoBtn.disabled = true;
    resetDemoBtn.textContent = "Сброс…";

    try {
      const res = await apiRequest("/api/system/reset-demo", { method: "POST" });
      state.selectedDate = null;
      state.newsFilter = "all";
      state.newsCategory = "all";
      showToast(res.toast, "warning");
      await callbacks.onSystemReset();
    } catch (err) {
      showToast(err.message, "negative");
    } finally {
      resetDemoBtn.disabled = false;
      resetDemoBtn.textContent = "Сбросить демо-данные";
    }
  });

  return { load };
}

