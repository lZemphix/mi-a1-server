(function () {
  "use strict";

  var state = null;
  var editing = null;
  var selected = null;
  var favorites = {};
  var searchTimer = null;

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

  function money(value) {
    if (value === null || value === undefined) return "—";
    return Number(value).toLocaleString("ru-RU", { maximumFractionDigits: 0 }) + " ₽";
  }

  function setStatus(target, text, kind) {
    target.textContent = text || "";
    if (kind) target.setAttribute("data-state", kind);
    else target.removeAttribute("data-state");
  }

  function pad(value) { return String(value).padStart(2, "0"); }

  function todayISO() {
    var now = new Date();
    return now.getFullYear() + "-" + pad(now.getMonth() + 1) + "-" + pad(now.getDate());
  }

  function isoFromTs(timestamp) {
    var date = new Date(timestamp * 1000);
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function timeLeft(week) {
    var parts = [];
    if (week.days_left) parts.push(week.days_left + " дн.");
    if (week.hours_left) parts.push(week.hours_left + " ч.");
    if (!week.days_left && week.minutes_left) parts.push(week.minutes_left + " мин.");
    return parts.length ? parts.join(" ") : "меньше минуты";
  }

  // --- отрисовка ---

  function renderMetrics(data) {
    var week = data.week;
    el("week-value").textContent = "№" + week.number + " · " + week.start_label + " — " + week.end_label;
    el("week-note").textContent = "новый дроп: " + week.reset_label;

    el("left-value").textContent = timeLeft(week);
    var progress = el("left-progress");
    progress.hidden = false;
    progress.max = 168;
    progress.value = Math.max(0, (week.days_left || 0) * 24 + (week.hours_left || 0));

    var total = data.items.length;
    var inWeek = data.items.filter(function (item) { return item.in_week; }).length;
    el("items-value").textContent = String(total);
    el("items-note").textContent = total ? "на этой неделе: " + inWeek : "список пуст";

    var card = el("drop-value").parentNode;
    el("drop-value").textContent = data.completed ? "выбит" : "не выбит";
    el("drop-note").textContent = data.completed ? "неделя закрыта" : "напоминания активны";
    card.setAttribute("data-done", data.completed ? "1" : "0");
    var button = el("complete");
    button.hidden = false;
    button.textContent = data.completed ? "Снять отметку" : "Отметить";

    var goal = data.goal || {};
    if (goal.goal) {
      el("goal-value").textContent = Math.round((goal.progress || 0) * 100) + "%";
      el("goal-note").textContent = goal.remaining > 0
        ? "осталось " + money(goal.remaining)
        : "можно брать";
    } else {
      el("goal-value").textContent = "не задана";
      el("goal-note").textContent = "нажми, чтобы выбрать";
    }
  }

  function renderItems(data) {
    var list = el("items");
    list.textContent = "";
    if (!data.items.length) {
      list.appendChild(node("li", "empty", "Пока ничего не добавлено"));
      return;
    }
    data.items.forEach(function (item) {
      var row = node("li", "drop-row");

      var frame = node("span", "row-icon");
      if (item.color) frame.style.borderColor = item.color;
      if (item.icon) {
        var icon = document.createElement("img");
        icon.src = item.icon;
        icon.alt = "";
        icon.loading = "lazy";
        frame.appendChild(icon);
      }
      row.appendChild(frame);

      var body = node("div", "row-body");
      var heading = node("div", "row-heading");
      var left = node("div");

      var title = node("h3", null, item.item_name);
      if (item.in_week) {
        var weekBadge = node("span", "badge", "эта неделя");
        weekBadge.setAttribute("data-state", "week");
        title.appendChild(weekBadge);
      }
      if (item.status === "dropped") {
        var droppedBadge = node("span", "badge", "выбит");
        droppedBadge.setAttribute("data-state", "dropped");
        title.appendChild(droppedBadge);
      }
      left.appendChild(title);

      var meta = [];
      if (item.account_name) meta.push(item.account_name);
      if (item.quality) meta.push(item.quality);
      meta.push(item.week_start ? "неделя: " + item.week_label : "неделя не выбрана");
      if (item.price) meta.push(money(item.price));
      left.appendChild(node("p", "row-meta", meta.join(" · ")));

      heading.appendChild(left);
      body.appendChild(heading);

      var actions = node("div", "row-actions");
      var edit = node("button", null, "Изменить");
      edit.type = "button";
      edit.addEventListener("click", function () { startEdit(item); });
      var drop = node("button", null, item.status === "dropped" ? "Вернуть" : "Выбил");
      drop.type = "button";
      drop.addEventListener("click", function () { toggleDropped(item); });
      var remove = node("button", null, "Удалить");
      remove.type = "button";
      remove.addEventListener("click", function () { removeItem(item); });
      actions.appendChild(edit);
      actions.appendChild(drop);
      actions.appendChild(remove);
      body.appendChild(actions);

      row.appendChild(body);
      list.appendChild(row);
    });
  }

  function renderTemplates(data) {
    var list = el("template-list");
    list.textContent = "";
    if (!data.templates.length) {
      list.appendChild(node("li", "empty", "Пока пусто — жми ☆ в результатах поиска"));
    }
    data.templates.forEach(function (template) {
      var chip = node("li");
      if (template.icon) {
        var frame = node("span", "chip-icon");
        if (template.color) frame.style.borderColor = template.color;
        var img = document.createElement("img");
        img.src = template.icon;
        img.alt = "";
        img.loading = "lazy";
        frame.appendChild(img);
        chip.appendChild(frame);
      }
      chip.appendChild(node("span", "chip-label", template.item_name));
      var use = node("button", "chip-use", "в форму");
      use.type = "button";
      use.addEventListener("click", function () {
        selectItem({
          name: template.item_name,
          wears: template.wears || [],
          color: template.color || "",
          icon: template.icon || ""
        });
        if (template.quality) {
          el("item-quality").value = template.quality;
          loadPrice();
        }
        document.getElementById("add").scrollIntoView({ behavior: "smooth" });
      });
      var remove = node("button", null, "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Убрать из избранного");
      remove.addEventListener("click", function () { removeRecord("/api/templates/" + template.id); });
      chip.appendChild(use);
      chip.appendChild(remove);
      list.appendChild(chip);
    });
  }

  function renderQualities(data) {
    var select = el("item-quality");
    var current = select.value;
    var list = selected && selected.wears && selected.wears.length ? selected.wears : data.qualities;
    select.textContent = "";
    var none = node("option", null, list === data.qualities ? "Не важно / кейс" : "Не важно");
    none.value = "";
    select.appendChild(none);
    list.forEach(function (quality) {
      var option = node("option", null, quality);
      option.value = quality;
      select.appendChild(option);
    });
    select.value = list.indexOf(current) >= 0 ? current : "";
  }

  function renderAccounts(data) {
    var select = el("item-account");
    var current = select.value;
    select.textContent = "";
    data.accounts.forEach(function (account) {
      var option = node("option", null, account.name);
      option.value = String(account.id);
      select.appendChild(option);
    });
    if (current && data.accounts.some(function (a) { return String(a.id) === current; })) {
      select.value = current;
    }

    var list = el("account-list");
    list.textContent = "";
    if (!data.accounts.length) {
      list.appendChild(node("li", "empty", "Нет аккаунтов"));
    }
    data.accounts.forEach(function (account) {
      var chip = node("li");
      chip.appendChild(node("span", "chip-label", account.name));
      var remove = node("button", null, "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Удалить аккаунт");
      remove.addEventListener("click", function () {
        if (!window.confirm("Удалить аккаунт «" + account.name + "»? Дропы останутся без аккаунта.")) return;
        removeRecord("/api/accounts/" + account.id);
      });
      chip.appendChild(remove);
      list.appendChild(chip);
    });
  }

  function renderReminders(data) {
    el("rem-enabled").checked = !!data.reminders.enabled;
    el("rem-time").value = data.reminders.time || "09:00";
  }

  function renderCatalog(data) {
    var note = el("catalog-note");
    var catalog = data.catalog || { count: 0 };
    if (!catalog.count) {
      note.textContent = "Каталог CS2 ещё не загружен — качается в фоне.";
      setTimeout(load, 8000);
      return;
    }
    var when = catalog.updated
      ? " · обновлён " + new Date(catalog.updated * 1000).toLocaleDateString("ru-RU")
      : "";
    note.textContent = "В каталоге " + catalog.count + " предметов" + when;
  }

  function render(data) {
    state = data;
    favorites = {};
    data.templates.forEach(function (item) { favorites[item.item_name] = item.id; });
    renderMetrics(data);
    renderItems(data);
    renderTemplates(data);
    renderQualities(data);
    renderAccounts(data);
    renderReminders(data);
    renderCatalog(data);
  }

  function load() {
    var connection = el("connection");
    return api("/api/state").then(function (data) {
      render(data);
      connection.setAttribute("data-state", "ok");
      connection.textContent = "На связи";
      el("updated").textContent = "обновлено " + new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
    }).catch(function (error) {
      connection.setAttribute("data-state", "error");
      connection.textContent = "Нет связи";
      setStatus(el("form-status"), error.message, "error");
    });
  }

  // --- поиск ---

  function hideResults() {
    var list = el("search-results");
    list.hidden = true;
    list.textContent = "";
  }

  function runSearch() {
    var query = el("search").value.trim();
    if (query.length < 2) {
      hideResults();
      return;
    }
    fetch("/api/search?q=" + encodeURIComponent(query))
      .then(function (response) { return response.json(); })
      .then(renderResults)
      .catch(hideResults);
  }

  function renderResults(data) {
    var list = el("search-results");
    list.textContent = "";
    if (!data.items || !data.items.length) {
      hideResults();
      return;
    }
    data.items.forEach(function (item) {
      var row = node("li");
      var button = node("div", "search-result");
      button.setAttribute("role", "button");
      button.tabIndex = 0;

      var frame = node("span", "sr-icon");
      if (item.color) frame.style.borderColor = item.color;
      var icon = document.createElement("img");
      icon.src = item.icon;
      icon.alt = "";
      icon.loading = "lazy";
      frame.appendChild(icon);
      button.appendChild(frame);

      button.appendChild(node("span", "sr-name", item.name));

      var favorite = Boolean(favorites[item.name]);
      var star = node("button", "sr-star", favorite ? "★" : "☆");
      star.type = "button";
      star.setAttribute("aria-label", favorite ? "Убрать из избранного" : "В избранное");
      star.setAttribute("data-on", favorite ? "1" : "0");
      star.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        toggleFavorite(item);
      });
      button.appendChild(star);

      button.addEventListener("click", function () { selectItem(item); });
      button.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectItem(item);
        }
      });
      row.appendChild(button);
      list.appendChild(row);
    });
    list.hidden = false;
  }

  function toggleFavorite(item) {
    var id = favorites[item.name];
    var request = id
      ? api("/api/templates/" + id, { method: "DELETE" })
      : api("/api/templates", { method: "POST", body: { item_name: item.name } });
    request.then(load).then(function () {
      if (el("search").value.trim().length >= 2) runSearch();
    }).catch(function (error) {
      setStatus(el("form-status"), error.message, "error");
    });
  }

  function selectItem(item) {
    selected = item;
    hideResults();
    el("search").value = "";
    el("picked").textContent = item.name;
    el("picked").setAttribute("data-state", "ok");
    if (state) renderQualities(state);
    loadPrice();
  }

  function loadPrice() {
    var name = selected ? selected.name : "";
    var quality = el("item-quality").value;
    var box = el("price");
    if (!name) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    box.hidden = false;
    box.textContent = "смотрю цену…";
    fetch("/api/price?name=" + encodeURIComponent(name) + "&quality=" + encodeURIComponent(quality))
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) {
          box.textContent = "цена не найдена";
          return;
        }
        var parts = [];
        if (data.lowest) parts.push("от " + data.lowest);
        if (data.median) parts.push("медиана " + data.median);
        if (data.volume) parts.push("объём " + data.volume);
        box.textContent = parts.length ? parts.join(" · ") : "цена не найдена";
      })
      .catch(function () { box.textContent = "цена недоступна"; });
  }

  // --- неделя по дате ---

  function updateWeekHint() {
    var hint = el("week-hint");
    var value = el("item-date").value;
    if (!value) {
      hint.textContent = "неделя определится по дате";
      hint.removeAttribute("data-state");
      return;
    }
    fetch("/api/week-of?date=" + encodeURIComponent(value))
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data.error) {
          hint.textContent = data.error;
          hint.setAttribute("data-state", "error");
          return;
        }
        hint.textContent = data.label;
        hint.setAttribute("data-state", "ok");
      })
      .catch(function () {
        hint.textContent = "не удалось определить неделю";
        hint.setAttribute("data-state", "error");
      });
  }

  // --- действия с предметами ---

  function startEdit(item) {
    editing = item.id;
    selected = {
      name: item.item_name,
      wears: item.wears || [],
      color: item.color || "",
      icon: item.icon || ""
    };
    el("item-id").value = String(item.id);
    el("picked").textContent = item.item_name;
    el("picked").setAttribute("data-state", "ok");
    if (state) renderQualities(state);
    el("item-quality").value = item.quality || "";
    if (item.account_id) el("item-account").value = String(item.account_id);
    el("item-date").value = item.week_start ? isoFromTs(item.week_start) : todayISO();
    updateWeekHint();
    el("submit-item").textContent = "Сохранить";
    el("cancel-edit").hidden = false;
    loadPrice();
    document.getElementById("add").scrollIntoView({ behavior: "smooth" });
  }

  function resetForm() {
    editing = null;
    selected = null;
    el("item-form").reset();
    el("item-id").value = "";
    el("item-date").value = todayISO();
    el("picked").textContent = "Предмет не выбран — найди его в поиске выше";
    el("picked").removeAttribute("data-state");
    el("price").hidden = true;
    el("price").textContent = "";
    if (state) {
      renderQualities(state);
      renderAccounts(state);
    }
    updateWeekHint();
    hideResults();
    el("submit-item").textContent = "Добавить";
    el("cancel-edit").hidden = true;
    setStatus(el("form-status"), "");
  }

  function toggleDropped(item) {
    var dropped = item.status === "dropped";
    api("/api/items/" + item.id, {
      method: "PUT",
      body: { status: dropped ? "active" : "dropped" }
    }).then(function () {
      if (!dropped) return api("/api/week/complete", { method: "POST", body: { completed: true, item_id: item.id } });
      return null;
    }).then(load).catch(function (error) {
      setStatus(el("form-status"), error.message, "error");
    });
  }

  function removeItem(item) {
    if (!window.confirm("Удалить «" + item.item_name + "»?")) return;
    api("/api/items/" + item.id, { method: "DELETE" }).then(load).catch(function (error) {
      setStatus(el("form-status"), error.message, "error");
    });
  }

  function removeRecord(path) {
    api(path, { method: "DELETE" }).then(load).catch(function (error) {
      setStatus(el("form-status"), error.message, "error");
    });
  }

  // --- модальное окно ---

  function openSettings() {
    el("settings-modal").hidden = false;
  }

  function closeSettings() {
    el("settings-modal").hidden = true;
  }

  document.addEventListener("DOMContentLoaded", function () {
    el("item-form").addEventListener("submit", function (event) {
      event.preventDefault();
      if (!selected) {
        setStatus(el("form-status"), "Сначала выбери предмет в поиске.", "error");
        return;
      }
      var payload = {
        item_name: selected.name,
        quality: el("item-quality").value,
        account_id: el("item-account").value ? parseInt(el("item-account").value, 10) : null,
        date: el("item-date").value
      };
      var request = editing
        ? api("/api/items/" + editing, { method: "PUT", body: payload })
        : api("/api/items", { method: "POST", body: payload });
      request.then(function () {
        setStatus(el("form-status"), editing ? "Сохранено." : "Добавлено.", "ok");
        resetForm();
        return load();
      }).catch(function (error) {
        setStatus(el("form-status"), error.message, "error");
      });
    });

    el("cancel-edit").addEventListener("click", resetForm);

    el("search").addEventListener("input", function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(runSearch, 250);
    });
    el("search").addEventListener("keydown", function (event) {
      if (event.key === "Escape") hideResults();
    });
    el("item-quality").addEventListener("change", loadPrice);
    el("item-date").addEventListener("change", updateWeekHint);
    el("item-date").addEventListener("input", updateWeekHint);
    el("item-date").max = todayISO();

    el("reminder-form").addEventListener("submit", function (event) {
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

    el("account-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var name = el("account-name").value.trim();
      if (!name) return;
      api("/api/accounts", { method: "POST", body: { name: name } }).then(function () {
        el("account-name").value = "";
        setStatus(el("account-status"), "Аккаунт добавлен.", "ok");
        return load();
      }).catch(function (error) {
        setStatus(el("account-status"), error.message, "error");
      });
    });

    el("complete").addEventListener("click", function () {
      var completed = !(state && state.completed);
      api("/api/week/complete", { method: "POST", body: { completed: completed } }).then(load).catch(function (error) {
        setStatus(el("form-status"), error.message, "error");
      });
    });

    el("refresh").addEventListener("click", load);

    el("settings-open").addEventListener("click", openSettings);
    document.querySelectorAll("[data-close]").forEach(function (item) {
      item.addEventListener("click", closeSettings);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeSettings();
    });

    el("item-date").value = todayISO();
    updateWeekHint();
    load();
    setInterval(load, 60000);
  });
})();
