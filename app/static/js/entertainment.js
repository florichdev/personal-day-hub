/**
 * Модуль «Развлечения дня»: детерминированная установка/гороскоп, карта Таро и кубик d6.
 */

import { apiRequest, escapeHtml, formatRussianDate, showToast } from "./api.js";

// Позиции точек на сетке 3×3 (индексы 0..8) для граней 1..6
const DICE_PIPS = {
  1: [4],
  2: [2, 6],
  3: [2, 4, 6],
  4: [0, 2, 6, 8],
  5: [0, 2, 4, 6, 8],
  6: [0, 2, 3, 5, 6, 8],
};

function renderDieFaceHtml(value, isRolling = false) {
  if (!value) {
    return `<div class="dice-face is-empty${isRolling ? " is-rolling" : ""}" aria-label="Кубик не брошен">?</div>`;
  }
  const active = new Set(DICE_PIPS[value] || []);
  const pips = Array.from({ length: 9 }, (_, idx) =>
    `<span class="dice-pip${active.has(idx) ? "" : " is-off"}"></span>`
  ).join("");
  return `<div class="dice-face${isRolling ? " is-rolling" : ""}" aria-label="Выпало ${value}">${pips}</div>`;
}

export function createEntertainmentModule(state) {
  const disclaimerEl = document.getElementById("entertainment-disclaimer");
  const errorEl = document.getElementById("entertainment-error");
  const horoscopeBoxEl = document.getElementById("ent-horoscope-box");
  const tarotBoxEl = document.getElementById("ent-tarot-box");
  const diceBoxEl = document.getElementById("ent-dice-box");

  let latestData = null;

  function setError(message) {
    if (!message) {
      errorEl.textContent = "";
      errorEl.classList.add("is-hidden");
    } else {
      errorEl.textContent = message;
      errorEl.classList.remove("is-hidden");
    }
  }

  async function load() {
    setError("");
    const params = new URLSearchParams();
    if (state.selectedDate) params.set("date", state.selectedDate);

    if (!latestData) {
      horoscopeBoxEl.innerHTML = '<div class="state-loading">Загрузка гороскопа…</div>';
      tarotBoxEl.innerHTML = '<div class="state-loading">Подготовка колоды…</div>';
      diceBoxEl.innerHTML = '<div class="state-loading">Загрузка кубика…</div>';
    }

    try {
      const data = await apiRequest(`/api/entertainment?${params.toString()}`);
      latestData = data;
      renderAll(data);
      return data;
    } catch (err) {
      setError(`Не удалось загрузить развлекательный блок: ${err.message}`);
      throw err;
    }
  }

  function renderAll(data) {
    disclaimerEl.textContent = data.disclaimer;
    renderHoroscope(data);
    renderTarot(data);
    renderDice(data.dice);
  }

  function renderHoroscope(data) {
    const dateLabel = formatRussianDate(data.selected_date);

    const zodiacPill = data.zodiac
      ? `<span class="pill pill-accent">${escapeHtml(data.zodiac.symbol)} ${escapeHtml(data.zodiac.name)}</span>`
      : '<span class="pill">Знак не указан</span>';

    const moodPill = data.mood
      ? `<span class="pill">Настрой: ${escapeHtml(data.mood)}</span>`
      : "";

    const bodyHtml = data.requires_birth_date
      ? `
        <div class="ent-empty-note">
          Укажите дату рождения в блоке «Профиль пользователя», чтобы открыть персональный гороскоп по знаку зодиака.
        </div>
      `
      : `<p class="horoscope-text">${escapeHtml(data.horoscope)}</p>`;

    horoscopeBoxEl.innerHTML = `
      <div class="ent-tile-head">
        <h3 class="ent-tile-title">Установка и гороскоп</h3>
        <div class="horoscope-meta">
          <span class="pill">${escapeHtml(dateLabel)}</span>
          ${zodiacPill}
          ${moodPill}
        </div>
      </div>
      <blockquote class="affirmation-quote">«${escapeHtml(data.affirmation)}»</blockquote>
      ${bodyHtml}
    `;
  }

  function renderTarot(data) {
    const card = data.tarot_card;

    if (!card) {
      tarotBoxEl.innerHTML = `
        <div class="ent-tile-head">
          <h3 class="ent-tile-title">Карта Таро дня</h3>
          <span class="pill">${escapeHtml(data.selected_date)}</span>
        </div>
        <div class="tarot-deck" role="group" aria-label="Выберите одну из трёх закрытых карт">
          <button type="button" class="tarot-closed-card" data-tarot-draw="1" title="Вытянуть карту I">
            <span>I</span>
            <span class="tarot-closed-ornament">✦</span>
          </button>
          <button type="button" class="tarot-closed-card" data-tarot-draw="2" title="Вытянуть карту II">
            <span>II</span>
            <span class="tarot-closed-ornament">✦</span>
          </button>
          <button type="button" class="tarot-closed-card" data-tarot-draw="3" title="Вытянуть карту III">
            <span>III</span>
            <span class="tarot-closed-ornament">✦</span>
          </button>
        </div>
        <button type="button" class="btn btn-primary btn-sm" data-tarot-draw="1" id="btn-draw-tarot">
          Вытянуть карту дня
        </button>
        <p class="ent-rule-note">${escapeHtml(data.tarot_rule_text)}</p>
      `;
      return;
    }

    tarotBoxEl.innerHTML = `
      <div class="ent-tile-head">
        <h3 class="ent-tile-title">Карта Таро дня</h3>
        <span class="pill">${escapeHtml(card.draw_date)} · выбор #${card.draw_count}</span>
      </div>
      <div class="tarot-revealed">
        <span class="tarot-roman">АРКАН ${escapeHtml(card.roman)}</span>
        <span class="tarot-name">${escapeHtml(card.name)}</span>
        <span class="pill pill-accent">${escapeHtml(card.theme)}</span>
        <p class="tarot-meaning">${escapeHtml(card.meaning)}</p>
        <p class="tarot-advice"><strong>Совет:</strong> ${escapeHtml(card.advice)}</p>
      </div>
      <button type="button" class="btn btn-ghost btn-xs" data-tarot-redraw="1" id="btn-redraw-tarot">
        Вытянуть другую карту
      </button>
      <p class="ent-rule-note">${escapeHtml(data.tarot_rule_text)}</p>
    `;
  }

  function renderDice(dice, isRolling = false) {
    const last = dice?.last_roll || null;
    const history = dice?.history || [];

    const captionHtml = last
      ? `<p class="dice-caption">${escapeHtml(last.message)}</p>`
      : '<p class="dice-caption">Нажмите кнопку, чтобы бросить виртуальный кубик d6.</p>';

    const historyHtml = history.length
      ? `
        <div class="dice-history" title="Последние броски (слева — последний)">
          ${history
            .map(
              (item, idx) =>
                `<span class="dice-hist-chip${idx === 0 ? " is-latest" : ""}">${item.value}</span>`
            )
            .join("")}
        </div>
      `
      : "";

    diceBoxEl.innerHTML = `
      <div class="ent-tile-head">
        <h3 class="ent-tile-title">Виртуальный кубик</h3>
        <span class="pill mono">d6 · бросков: ${dice?.total_rolls ?? 0}</span>
      </div>
      <div class="dice-stage">
        ${renderDieFaceHtml(last ? last.value : null, isRolling)}
        ${captionHtml}
        ${historyHtml}
      </div>
      <button type="button" class="btn btn-primary btn-sm" data-dice-roll="1" id="btn-roll-dice">
        Бросить кубик
      </button>
      <p class="ent-rule-note">${escapeHtml(dice?.rule_text || "")}</p>
    `;
  }

  tarotBoxEl.addEventListener("click", async (event) => {
    const drawBtn = event.target.closest("[data-tarot-draw]");
    const redrawBtn = event.target.closest("[data-tarot-redraw]");
    if (!drawBtn && !redrawBtn) return;

    const slot = drawBtn ? Number(drawBtn.dataset.tarotDraw) || 1 : 1;
    const redraw = Boolean(redrawBtn);
    const targetDate = latestData?.selected_date || state.selectedDate || state.today;

    const triggerBtn = drawBtn || redrawBtn;
    triggerBtn.disabled = true;
    try {
      const res = await apiRequest("/api/entertainment/tarot", {
        method: "POST",
        body: JSON.stringify({
          date: targetDate,
          slot,
          redraw,
        }),
      });
      if (latestData) {
        latestData.tarot_card = res.card;
        renderTarot(latestData);
      }
      showToast(res.toast, "positive");
    } catch (err) {
      showToast(err.message, "negative");
      triggerBtn.disabled = false;
    }
  });

  diceBoxEl.addEventListener("click", async (event) => {
    const rollBtn = event.target.closest("[data-dice-roll]");
    if (!rollBtn) return;

    rollBtn.disabled = true;
    const face = diceBoxEl.querySelector(".dice-face");
    if (face) face.classList.add("is-rolling");

    try {
      const [res] = await Promise.all([
        apiRequest("/api/entertainment/dice", { method: "POST" }),
        new Promise((resolve) => window.setTimeout(resolve, 260)),
      ]);
      if (latestData) {
        latestData.dice = res.dice;
      }
      renderDice(res.dice, true);
      showToast(res.toast);
    } catch (err) {
      showToast(err.message, "negative");
      rollBtn.disabled = false;
    }
  });

  return { load };
}

