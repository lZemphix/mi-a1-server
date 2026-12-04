"use strict";

const brokerForm = document.getElementById("broker-form");
const tokenStatus = document.getElementById("broker-status");
const tokenButton = document.getElementById("save-token");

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

if (brokerForm) {
  brokerForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    tokenButton.disabled = true;
    tokenStatus.textContent = "Проверяем токен…";
    try {
      await send("token", { token: brokerForm.elements.token.value });
      brokerForm.reset();
      tokenButton.textContent = "Заменить токен";
      tokenStatus.textContent = "Токен сохранён. Снимок появится после синхронизации.";
    } catch (error) {
      tokenStatus.textContent = error.message;
    } finally {
      tokenButton.disabled = false;
    }
  });
}

async function start() {
  try {
    const response = await fetch("/api/session");
    if (!response.ok) return;
    const session = await response.json();
    if (!session.name) {
      window.location.replace("/login");
      return;
    }
    if (session.connected && tokenButton) tokenButton.textContent = "Заменить токен";
  } catch {
    const status = document.getElementById("account-status");
    if (status) status.textContent = "Настройки аккаунта сейчас недоступны.";
  }
}

start();