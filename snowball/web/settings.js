"use strict";

const userMenu = document.getElementById("user-menu");
const menuButton = document.getElementById("user-menu-button");
const avatarLetter = document.getElementById("avatar-letter");
const popover = document.getElementById("user-menu-popover");
const settingsItem = document.getElementById("menu-settings");
const logoutItem = document.getElementById("menu-logout");

function closeMenu() {
  if (!popover) return;
  popover.hidden = true;
  menuButton.setAttribute("aria-expanded", "false");
}

function openMenu() {
  if (!popover) return;
  popover.hidden = false;
  menuButton.setAttribute("aria-expanded", "true");
}

if (menuButton) {
  menuButton.addEventListener("click", (event) => {
    event.stopPropagation();
    if (popover.hidden) openMenu();
    else closeMenu();
  });
}

document.addEventListener("click", (event) => {
  if (userMenu && !userMenu.contains(event.target)) closeMenu();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeMenu();
});

async function send(path, data) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (response.status === 401) window.location.replace("/login");
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? "Запрос не выполнен.");
}

if (logoutItem) {
  logoutItem.addEventListener("click", async () => {
    logoutItem.disabled = true;
    try {
      await send("logout", {});
      window.location.replace("/login");
    } catch {
      logoutItem.disabled = false;
      const status = document.getElementById("account-status");
      if (status) status.textContent = "Не удалось выйти. Попробуй ещё раз.";
    }
  });
}

if (settingsItem) {
  settingsItem.addEventListener("click", () => {
    closeMenu();
    window.location.assign("/settings");
  });
}

async function showSettings() {
  try {
    const response = await fetch("/api/session");
    if (!response.ok) return;
    const session = await response.json();
    if (!session.name) {
      window.location.replace("/login");
      return;
    }
    const name = session.name.trim();
    if (avatarLetter) avatarLetter.textContent = (Array.from(name)[0] || "?").toUpperCase();
    if (userMenu) userMenu.hidden = false;
  } catch {
    const status = document.getElementById("account-status");
    if (status) status.textContent = "Настройки аккаунта сейчас недоступны.";
  }
}

showSettings();