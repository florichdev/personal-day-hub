/**
 * Модуль персональной ленты новостей: скоринг, объяснения и сигналы пользователя.
 */

import { apiRequest, escapeHtml, showToast } from "./api.js";

export function createNewsModule(state, callbacks) {
  const modePillEl = document.getElementById("news-mode-pill");
  const statusDetailEl = document.getElementById("news-status-detail");
  const refreshBtn = document.getElementById("btn-refresh-news");
  const viewFiltersEl = document.getElementById("news-view-filters");
  const catFiltersEl = document.getElementById("news-category-filters");
  const bookmarkedCountEl = document.getElementById("bookmarked-count");
  const visibleMetaEl = document.getElementById("news-visible-meta");
  const listEl = document.getElementById("news-list");

  function buildFilterParams() {
    const params = new URLSearchParams({ filter: state.newsFilter });
    if (state.newsCategory && state.newsCategory !== "all") {
      params.set("category", state.newsCategory);
    }
    return params.toString();
  }

  async function load() {
    const data = await apiRequest(`/api/news?${buildFilterParams()}`);
    render(data);
    return data;
  }

  function applyStatusBadge(el, mode, label, detail) {
    if (!el) return;
    el.textContent = label;
    el.title = detail || label;
    el.classList.remove("is-live", "is-partial", "is-fallback");
    if (mode === "rss") el.classList.add("is-live");
    else if (mode === "partial_rss") el.classList.add("is-partial");
    else el.classList.add("is-fallback");
  }

  function render(data) {
    applyStatusBadge(modePillEl, data.mode, data.mode_label, data.status_detail);
    statusDetailEl.textContent = data.status_detail;
    bookmarkedCountEl.textContent = String(data.bookmarked_count);

    viewFiltersEl.querySelectorAll("[data-news-filter]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.newsFilter === state.newsFilter);
    });

    const catButtons = [
      `<button type="button" class="chip${
        state.newsCategory === "all" ? " is-active" : ""
      }" data-news-cat="all">Все темы</button>`,
      ...data.categories.map(
        (cat) => `
          <button type="button" class="chip${
            state.newsCategory === cat ? " is-active" : ""
          }" data-news-cat="${escapeHtml(cat)}">${escapeHtml(cat)}</button>
        `
      ),
    ];
    catFiltersEl.innerHTML = catButtons.join("");

    const hiddenPart = data.hidden_count > 0 ? ` · скрыто: ${data.hidden_count}` : "";
    visibleMetaEl.textContent = `Показано: ${data.items.length} из ${data.total_visible}${hiddenPart}`;

    if (!data.items.length) {
      const emptyMsg =
        state.newsFilter === "bookmarked"
          ? "В закладках пока пусто — сохраните интересные материалы кнопкой «В закладки»."
          : "По выбранному фильтру новостей нет. Попробуйте сбросить фильтр или обновить ленту.";
      listEl.innerHTML = `<div class="empty-state">${emptyMsg}</div>`;
      return;
    }

    listEl.innerHTML = data.items
      .map((item) => {
        const exp = item.explanation;
        const interestMult = exp.interest_multiplier ?? 1.0;
        const combinedWeight = exp.category_weight * exp.source_weight * interestMult;
        const scoreClass =
          combinedWeight > 1.01
            ? "score-badge is-boosted"
            : combinedWeight < 0.99
            ? "score-badge is-lowered"
            : "score-badge";

        const originTag =
          item.origin === "fallback" ? '<span class="pill">демо</span>' : "";
        const interestTag = exp.interest_matched
          ? `<span class="pill pill-positive mono">Интерес ×${interestMult.toFixed(2)}</span>`
          : "";

        return `
          <article class="news-card" data-news-id="${escapeHtml(item.id)}">
            <div class="news-card-top">
              <div class="news-card-meta">
                <span class="rank-tag">#${item.rank}</span>
                <span class="pill pill-accent">${escapeHtml(item.category)}</span>
                <span>${escapeHtml(item.source)}</span>
                <span>·</span>
                <span>${escapeHtml(item.age_label)}</span>
                ${interestTag}
                ${originTag}
              </div>
              <span class="${scoreClass}" title="Итоговый скоринг ранжирования">
                Вес: ${item.score.toFixed(2)}
              </span>
            </div>

            <a
              class="news-title"
              href="${escapeHtml(item.url)}"
              target="_blank"
              rel="noopener noreferrer"
              data-news-action="read-link"
              data-id="${escapeHtml(item.id)}"
            >${escapeHtml(item.title)}</a>

            <p class="news-summary">${escapeHtml(item.summary)}</p>

            <details class="why-box">
              <summary>Почему показано здесь</summary>
              <div class="why-content">
                <div class="why-formula">${escapeHtml(exp.formula_text)}</div>
                <div>${escapeHtml(exp.summary_text)}</div>
              </div>
            </details>

            <div class="news-actions">
              <button
                type="button"
                class="action-btn${item.is_liked ? " is-active" : ""}"
                data-news-action="like"
                data-id="${escapeHtml(item.id)}"
                title="Повторный клик снимает оценку и откатывает вес"
              >${item.is_liked ? "Полезно ✓" : "Полезно"}</button>

              <button
                type="button"
                class="action-btn${item.is_read ? " is-read" : ""}"
                data-news-action="read"
                data-id="${escapeHtml(item.id)}"
                data-url="${escapeHtml(item.url)}"
              >${item.is_read ? "Прочитано ✓" : "Открыть / Прочитано"}</button>

              <button
                type="button"
                class="action-btn${item.is_bookmarked ? " is-active" : ""}"
                data-news-action="bookmark"
                data-id="${escapeHtml(item.id)}"
                title="Повторный клик убирает из закладок и откатывает вес"
              >${item.is_bookmarked ? "В закладках ✓" : "В закладки"}</button>

              <button
                type="button"
                class="action-btn is-hide"
                data-news-action="hide"
                data-id="${escapeHtml(item.id)}"
              >Скрыть</button>
            </div>
          </article>
        `;
      })
      .join("");
  }

  async function sendNewsAction(itemId, action) {
    try {
      const res = await apiRequest(
        `/api/news/${encodeURIComponent(itemId)}/action?${buildFilterParams()}`,
        {
          method: "POST",
          body: JSON.stringify({ action }),
        }
      );

      let variant = "default";
      if (!res.applied) {
        variant = "warning";
      } else if (res.action === "like" || res.action === "bookmark" || res.action === "read") {
        variant = "positive";
      } else if (res.action === "hide") {
        variant = "negative";
      }

      showToast(res.toast, variant);
      render(res.feed);
      await callbacks.onNewsMutated();
    } catch (err) {
      showToast(err.message, "negative");
    }
  }

  // Фильтры Все / Закладки
  viewFiltersEl.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-news-filter]");
    if (!btn) return;
    state.newsFilter = btn.dataset.newsFilter;
    await load();
  });

  // Фильтры по категориям
  catFiltersEl.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-news-cat]");
    if (!btn) return;
    state.newsCategory = btn.dataset.newsCat;
    await load();
  });

  // Кнопка «Обновить ленту»
  refreshBtn.addEventListener("click", async () => {
    refreshBtn.disabled = true;
    const originalText = refreshBtn.textContent;
    refreshBtn.textContent = "Обновление…";
    try {
      const res = await apiRequest(`/api/news/refresh?${buildFilterParams()}`, {
        method: "POST",
      });
      render(res.feed);
      const variant = res.feed.mode === "rss" ? "positive" : "warning";
      showToast(res.toast, variant);
      await callbacks.onNewsMutated();
    } catch (err) {
      showToast(err.message, "negative");
    } finally {
      refreshBtn.disabled = false;
      refreshBtn.textContent = originalText;
    }
  });

  // Действия на карточках новостей
  listEl.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-news-action]");
    if (!target) return;

    const action = target.dataset.newsAction;
    const itemId = target.dataset.id;

    if (action === "read-link") {
      // Переход по ссылке происходит штатно в новой вкладке, параллельно фиксируем сигнал чтения
      void sendNewsAction(itemId, "read");
      return;
    }

    if (action === "read") {
      const url = target.dataset.url;
      if (url && !event.ctrlKey && !event.metaKey) {
        window.open(url, "_blank", "noopener,noreferrer");
      }
      await sendNewsAction(itemId, "read");
      return;
    }

    await sendNewsAction(itemId, action);
  });

  return { load, render };
}

