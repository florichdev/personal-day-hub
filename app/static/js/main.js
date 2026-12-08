/**
 * Точка входа фронтенда: инициализация модулей, переключение вкладок, синхронизация и кнопка «Наверх».
 */

import { clearToasts, showToast } from "./api.js";
import { createAdaptationModule } from "./adaptation.js";
import { createCalendarModule } from "./calendar.js";
import { createEntertainmentModule } from "./entertainment.js";
import { createHabitsModule } from "./habits.js";
import { createNewsModule } from "./news.js";
import { createProfileModule } from "./profile.js";

const state = {
  activeTab: "dashboard",
  selectedDate: null,
  today: null,
  calendarView: "week",
  newsFilter: "all",
  newsCategory: "all",
};

const tabButtons = document.querySelectorAll("[data-tab]");
const viewDashboardEl = document.getElementById("view-dashboard");
const viewAdaptationEl = document.getElementById("view-adaptation");
const jumpTodayBtn = document.getElementById("btn-jump-today");
const scrollTopBtn = document.getElementById("btn-scroll-top");

let profileMod;
let calendarMod;
let habitsMod;
let entertainmentMod;
let newsMod;
let adaptationMod;

function switchTab(tabName) {
  state.activeTab = tabName;
  clearToasts();
  tabButtons.forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.tab === tabName);
  });
  viewDashboardEl.classList.toggle("is-active", tabName === "dashboard");
  viewAdaptationEl.classList.toggle("is-active", tabName === "adaptation");

  if (tabName === "adaptation") {
    void adaptationMod.load();
  }
}

async function reloadAll() {
  await calendarMod.load();
  await Promise.all([
    profileMod.load(),
    habitsMod.load(),
    entertainmentMod.load(),
    newsMod.load(),
    adaptationMod.load(),
  ]);
}

profileMod = createProfileModule(state, {
  async onProfileUpdated(res, { birthDateChanged }) {
    if (res.feed) {
      newsMod.render(res.feed);
    } else {
      await newsMod.load();
    }
    const tasks = [adaptationMod.load()];
    if (birthDateChanged) {
      tasks.push(entertainmentMod.load());
    }
    await Promise.all(tasks);
  },
});

calendarMod = createCalendarModule(state, {
  async onDateChanged() {
    await Promise.all([
      calendarMod.load(),
      habitsMod.load(),
      entertainmentMod.load(),
    ]);
  },
});

habitsMod = createHabitsModule(state, {
  async onHabitsMutated() {
    await Promise.all([habitsMod.load(), calendarMod.load(), adaptationMod.load()]);
  },
});

entertainmentMod = createEntertainmentModule(state);

newsMod = createNewsModule(state, {
  async onNewsMutated() {
    await adaptationMod.load();
  },
});

adaptationMod = createAdaptationModule(state, {
  async onSystemReset() {
    await reloadAll();
  },
});

tabButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    switchTab(btn.dataset.tab);
  });
});

jumpTodayBtn.addEventListener("click", async () => {
  state.selectedDate = state.today || null;
  switchTab("dashboard");
  await Promise.all([calendarMod.load(), habitsMod.load(), entertainmentMod.load()]);
  showToast("Показан сегодняшний день");
});

// Плавающая кнопка «Наверх»
function updateScrollTopVisibility() {
  if (!scrollTopBtn) return;
  scrollTopBtn.classList.toggle("is-visible", window.scrollY > 360);
}

window.addEventListener("scroll", updateScrollTopVisibility, { passive: true });
scrollTopBtn?.addEventListener("click", () => {
  window.scrollTo({ top: 0, behavior: "smooth" });
});

document.addEventListener("DOMContentLoaded", async () => {
  updateScrollTopVisibility();
  try {
    await reloadAll();
  } catch (err) {
    showToast(`Не удалось загрузить данные: ${err.message}`, "negative");
  }
});
