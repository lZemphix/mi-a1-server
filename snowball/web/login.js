"use strict";

const form = document.getElementById("login-form");
const message = document.getElementById("login-status");
const title = document.getElementById("login-title");
const submit = document.getElementById("login-submit");
const toggle = document.getElementById("switch-mode");
const setupField = document.getElementById("setup-field");
const password = form.elements.password;
const code = form.elements.code;
let mode = "login";

function show(next) {
  mode = next;
  const setup = mode === "setup";
  const signingIn = mode === "login";
  title.textContent = setup ? "Настройка владельца" : signingIn ? "Вход" : "Новый аккаунт";
  submit.textContent = signingIn ? "Войти" : "Создать аккаунт";
  toggle.hidden = setup;
  toggle.textContent = signingIn ? "Создать аккаунт" : "Уже есть аккаунт";
  password.autocomplete = signingIn ? "current-password" : "new-password";
  password.minLength = signingIn ? 1 : 12;
  document.getElementById("password-hint").hidden = signingIn;
  setupField.hidden = !setup;
  code.disabled = !setup;
  code.required = setup;
  form.hidden = false;
  message.textContent = "";
}

toggle.addEventListener("click", () => {
  password.value = "";
  show(mode === "login" ? "register" : "login");
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  submit.disabled = true;
  toggle.disabled = true;
  message.textContent = "";
  const payload = Object.fromEntries(new FormData(form));
  try {
    const result = await fetch("/api/" + mode, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (result.ok) {
      window.location.replace("/");
      return;
    }
    message.textContent = (await result.json()).error ?? "Не удалось войти.";
  } catch {
    message.textContent = "Не удалось связаться со Snowball.";
  } finally {
    submit.disabled = false;
    toggle.disabled = false;
  }
});

async function start() {
  try {
    const response = await fetch("/api/session");
    if (!response.ok) throw new Error("Session unavailable");
    const state = await response.json();
    if (state.name) window.location.replace("/");
    else show(state.setup ? "setup" : "login");
  } catch {
    message.textContent = "Страница входа сейчас недоступна. Обнови страницу.";
  }
}

start();
