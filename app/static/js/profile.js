/**
 * Модуль профиля пользователя: дата рождения (валидация, возраст, зодиак) и интересы для ленты.
 */

import { apiRequest, escapeHtml, showToast } from "./api.js";

export function createProfileModule(state, callbacks) {
  const summaryEl = document.getElementById("profile-summary");
  const formEl = document.getElementById("profile-date-form");
  const birthInputEl = document.getElementById("profile-birth-input");
  const saveBtnEl = document.getElementById("btn-save-birth");
  const clearBtnEl = document.getElementById("btn-clear-birth");
  const errorEl = document.getElementById("profile-birth-error");
  const boostBadgeEl = document.getElementById("profile-boost-badge");
  const interestsListEl = document.getElementById("profile-interests-list");

  let currentProfile = null;

  function setError(message) {
    if (!message) {
      errorEl.textContent = "";
      errorEl.classList.add("is-hidden");
    } else {
      errorEl.textContent = message;
      errorEl.classList.remove("is-hidden");
    }
  }

  function buildFeedParams() {
    const params = new URLSearchParams({ filter: state.newsFilter });
    if (state.newsCategory && state.newsCategory !== "all") {
      params.set("category", state.newsCategory);
    }
    return params.toString();
  }

  async function load() {
    summaryEl.innerHTML = '<div class="state-loading">Загрузка профиля…</div>';
    try {
      const data = await apiRequest("/api/profile");
      currentProfile = data;
      render(data);
      return data;
    } catch (err) {
      summaryEl.innerHTML = `<div class="form-error">Не удалось загрузить профиль: ${escapeHtml(
        err.message
      )}</div>`;
      throw err;
    }
  }

  function render(profile) {
    setError("");
    birthInputEl.value = profile.birth_date || "";
    boostBadgeEl.textContent = `Бонус ×${profile.interest_boost_multiplier.toFixed(2)}`;

    if (profile.birth_date && profile.zodiac && profile.age_label) {
      summaryEl.innerHTML = `
        <div class="profile-metrics">
          <span class="profile-metric-pill mono">${escapeHtml(profile.age_label)}</span>
          <span class="profile-metric-pill">
            <span>${escapeHtml(profile.zodiac.symbol)}</span>
            <span>${escapeHtml(profile.zodiac.name)}</span>
          </span>
        </div>
        <p class="profile-metric-sub">
          ${escapeHtml(profile.zodiac.date_range)} · стихия: ${escapeHtml(profile.zodiac.element)}
        </p>
      `;
    } else {
      summaryEl.innerHTML = `
        <div class="ent-empty-note">
          Укажите дату рождения, чтобы рассчитать возраст, знак зодиака и персональный гороскоп.
        </div>
      `;
    }

    const activeSet = new Set(profile.interests || []);
    interestsListEl.innerHTML = profile.available_interests
      .map((cat) => {
        const isActive = activeSet.has(cat);
        return `
          <button
            type="button"
            class="interest-chip${isActive ? " is-active" : ""}"
            data-interest-cat="${escapeHtml(cat)}"
            aria-pressed="${isActive ? "true" : "false"}"
          >
            <span>${isActive ? "✓" : "+"}</span>
            <span>${escapeHtml(cat)}</span>
          </button>
        `;
      })
      .join("");
  }

  async function submitBirthDate(rawDate) {
    setError("");
    saveBtnEl.disabled = true;
    clearBtnEl.disabled = true;
    try {
      const res = await apiRequest(`/api/profile?${buildFeedParams()}`, {
        method: "PUT",
        body: JSON.stringify({ birth_date: rawDate || null }),
      });
      currentProfile = res.profile;
      render(res.profile);
      showToast(res.toast, "positive");
      await callbacks.onProfileUpdated(res, { birthDateChanged: true });
    } catch (err) {
      setError(err.message);
      showToast(err.message, "negative");
    } finally {
      saveBtnEl.disabled = false;
      clearBtnEl.disabled = false;
    }
  }

  formEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    const raw = birthInputEl.value.trim();
    if (!raw) {
      setError("Выберите дату рождения или нажмите «Очистить».");
      return;
    }
    await submitBirthDate(raw);
  });

  clearBtnEl.addEventListener("click", async () => {
    birthInputEl.value = "";
    await submitBirthDate(null);
  });

  birthInputEl.addEventListener("input", () => setError(""));

  interestsListEl.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-interest-cat]");
    if (!btn || !currentProfile) return;

    const category = btn.dataset.interestCat;
    const currentSet = new Set(currentProfile.interests || []);
    if (currentSet.has(category)) {
      currentSet.delete(category);
    } else {
      currentSet.add(category);
    }

    const nextInterests = Array.from(currentSet);
    btn.disabled = true;
    try {
      const res = await apiRequest(`/api/profile?${buildFeedParams()}`, {
        method: "PUT",
        body: JSON.stringify({ interests: nextInterests }),
      });
      currentProfile = res.profile;
      render(res.profile);
      showToast(res.toast, "positive");
      await callbacks.onProfileUpdated(res, { birthDateChanged: false });
    } catch (err) {
      showToast(err.message, "negative");
    } finally {
      btn.disabled = false;
    }
  });

  return { load };
}

