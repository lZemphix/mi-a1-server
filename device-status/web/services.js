"use strict";

const cards = Array.from(document.querySelectorAll(".service-link"));
const healthNames = { nextcloud: "Nextcloud", adguard: "AdGuard Home" };

async function load() {
  try {
    const response = await fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout(6000) });
    if (!response.ok) return;
    const data = await response.json();
    const byName = Object.fromEntries(data.map((item) => [item.name, item]));
    for (const card of cards) {
      const name = card.querySelector("h2")?.textContent.trim();
      const label = card.querySelector(".service-health");
      const health = byName[name];
      if (label && health) {
        label.dataset.state = health.ok ? "ok" : "down";
        label.textContent = health.ok ? `онлайн · ${health.latency} мс` : "недоступен";
      }
      const toggle = card.querySelector(".service-toggle");
      if (toggle) {
        const online = Boolean(byName[healthNames[toggle.dataset.name]]?.ok);
        toggle.textContent = online ? "Выключить" : "Включить";
        toggle.dataset.online = online ? "1" : "0";
      }
    }
  } catch {
    /* сеть недоступна — оставляем прежний статус */
  }
}

document.querySelectorAll(".service-toggle").forEach((button) => {
  button.addEventListener("click", async (event) => {
    event.preventDefault();
    event.stopPropagation();
    const name = button.dataset.name;
    const action = button.dataset.online === "1" ? "stop" : "start";
    const previous = button.textContent;
    button.disabled = true;
    button.textContent = "…";
    try {
      await fetch("/api/services/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, action }),
      });
    } catch {
      /* игнорируем — обновим статус ниже */
    }
    button.disabled = false;
    button.textContent = previous;
    setTimeout(load, 1500);
  });
});

load();
setInterval(load, 15000);