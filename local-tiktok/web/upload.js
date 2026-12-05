"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("upload-form");
const fileInput = byId("file");
const status = byId("status");
const submit = byId("submit");
const storageForm = byId("storage-form");
const storageInput = byId("storage");
const storageStatus = byId("storage-status");

async function loadSettings() {
  try {
    const response = await fetch("/api/settings");
    if (!response.ok) return;
    const data = await response.json();
    if (data.storage) storageInput.value = data.storage;
  } catch {
    /* ignore */
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = fileInput.files[0];
  if (!file) {
    status.textContent = "Выбери видео.";
    return;
  }
  submit.disabled = true;
  status.textContent = "Загружаем…";
  const params = new URLSearchParams({
    author: byId("author").value,
    hashtags: byId("hashtags").value,
    description: byId("description").value,
    filename: file.name,
  });
  try {
    const response = await fetch(`/api/upload?${params}`, {
      method: "PUT",
      body: file,
      signal: AbortSignal.timeout(120000),
    });
    if (!response.ok) throw new Error("Не удалось загрузить видео.");
    form.reset();
    status.textContent = "Готово. Видео в ленте.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

storageForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const value = storageInput.value.trim();
  if (!value) {
    storageStatus.textContent = "Укажи папку.";
    return;
  }
  try {
    const response = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ storage: value }),
    });
    if (!response.ok) throw new Error("Не удалось сохранить.");
    storageStatus.textContent = "Сохранено.";
  } catch (error) {
    storageStatus.textContent = error.message;
  }
});

loadSettings();