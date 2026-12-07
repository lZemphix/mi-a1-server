(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };

  function api(path, options) {
    var opts = options || {};
    return fetch(path, {
      method: opts.method || "GET",
      headers: opts.body ? { "Content-Type": "application/json" } : undefined,
      body: opts.body ? JSON.stringify(opts.body) : undefined
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || "Ошибка " + response.status);
        return data;
      });
    });
  }

  function node(tag, className, text) {
    var item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined && text !== null) item.textContent = text;
    return item;
  }

  function setStatus(target, text, kind) {
    if (!target) return;
    target.textContent = text || "";
    if (kind) target.setAttribute("data-state", kind);
    else target.removeAttribute("data-state");
  }

  function renderAccounts(accounts) {
    var list = el("account-list");
    if (!list) return;
    list.textContent = "";
    if (!accounts.length) {
      list.appendChild(node("li", "empty", "Нет аккаунтов"));
    }
    accounts.forEach(function (account) {
      var chip = node("li");
      chip.appendChild(node("span", "chip-label", account.name));
      var remove = node("button", null, "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Удалить аккаунт");
      remove.addEventListener("click", function () {
        if (!window.confirm("Удалить аккаунт «" + account.name + "»? Дропы останутся без аккаунта.")) return;
        api("/api/accounts/" + account.id, { method: "DELETE" }).then(refresh).then(changed).catch(function (error) {
          setStatus(el("account-status"), error.message, "error");
        });
      });
      chip.appendChild(remove);
      list.appendChild(chip);
    });
  }

  function renderCatalog(catalog) {
    var note = el("catalog-note");
    if (!note) return;
    if (!catalog || !catalog.count) {
      note.textContent = "Каталог CS2 ещё не загружен — качается в фоне.";
      return;
    }
    var when = catalog.updated
      ? " · обновлён " + new Date(catalog.updated * 1000).toLocaleDateString("ru-RU")
      : "";
    note.textContent = "В каталоге " + catalog.count + " предметов" + when;
  }

  function refresh() {
    return api("/api/state").then(function (data) {
      if (el("rem-enabled")) el("rem-enabled").checked = !!data.reminders.enabled;
      if (el("rem-time")) el("rem-time").value = data.reminders.time || "09:00";
      renderAccounts(data.accounts || []);
      renderCatalog(data.catalog);
      return data;
    });
  }

  function changed() {
    document.dispatchEvent(new Event("settings:changed"));
  }

  function open() {
    var modal = el("settings-modal");
    if (!modal) return;
    modal.hidden = false;
    refresh().catch(function () {});
  }

  function close() {
    var modal = el("settings-modal");
    if (modal) modal.hidden = true;
  }

  document.addEventListener("DOMContentLoaded", function () {
    var openButton = el("settings-open");
    if (openButton) openButton.addEventListener("click", open);
    document.querySelectorAll("[data-close]").forEach(function (item) {
      item.addEventListener("click", close);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") close();
    });

    var reminderForm = el("reminder-form");
    if (reminderForm) {
      reminderForm.addEventListener("submit", function (event) {
        event.preventDefault();
        api("/api/reminders", {
          method: "POST",
          body: { enabled: el("rem-enabled").checked, time: el("rem-time").value || "09:00" }
        }).then(function (data) {
          setStatus(el("rem-status"), "Сохранено: " + (data.enabled ? "включены" : "выключены") + " в " + data.time, "ok");
        }).catch(function (error) {
          setStatus(el("rem-status"), error.message, "error");
        });
      });
    }

    var accountForm = el("account-form");
    if (accountForm) {
      accountForm.addEventListener("submit", function (event) {
        event.preventDefault();
        var name = el("account-name").value.trim();
        if (!name) return;
        api("/api/accounts", { method: "POST", body: { name: name } }).then(function () {
          el("account-name").value = "";
          setStatus(el("account-status"), "Аккаунт добавлен.", "ok");
          return refresh();
        }).then(changed).catch(function (error) {
          setStatus(el("account-status"), error.message, "error");
        });
      });
    }

    if (window.location.hash === "#settings") open();
  });

  window.Settings = { open: open, close: close, refresh: refresh };
})();
