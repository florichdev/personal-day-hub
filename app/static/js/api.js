/**
 * HTTP-клиент для REST API, утилиты экранирования и тост-уведомления.
 */

export async function apiRequest(url, options = {}) {
  const config = {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  };

  const response = await fetch(url, config);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : null;

  if (!response.ok) {
    const detail = data?.detail || `Ошибка HTTP ${response.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function formatRussianDate(isoDate) {
  if (!isoDate) return "—";
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  return dt.toLocaleDateString("ru-RU", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
}

export function shiftIsoDate(isoDate, deltaDays) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  dt.setDate(dt.getDate() + deltaDays);
  const yy = dt.getFullYear();
  const mm = String(dt.getMonth() + 1).padStart(2, "0");
  const dd = String(dt.getDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

export function formatLogTime(isoTimestamp) {
  try {
    const dt = new Date(isoTimestamp);
    return dt.toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return isoTimestamp;
  }
}

export function clearToasts() {
  const stack = document.getElementById("toast-stack");
  if (stack) stack.innerHTML = "";
}

export function showToast(message, variant = "default") {
  const stack = document.getElementById("toast-stack");
  if (!stack || !message) return;

  const toast = document.createElement("div");
  toast.className = `toast${variant !== "default" ? ` is-${variant}` : ""}`;
  toast.textContent = message;

  const remove = () => {
    if (toast.parentNode) toast.parentNode.removeChild(toast);
  };
  toast.addEventListener("click", remove);
  stack.appendChild(toast);

  // Держим не более 2 видимых тостов, чтобы не перекрывать интерфейс
  while (stack.children.length > 2) {
    stack.removeChild(stack.firstChild);
  }

  window.setTimeout(remove, 4800);
}
