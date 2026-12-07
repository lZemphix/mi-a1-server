(function () {
  "use strict";

  var state = null;
  var editing = null;
  var picked = null;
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

  function setStatus(target, text, kind) {
    target.textContent = text || "";
    if (kind) target.setAttribute("data-state", kind);
    else target.removeAttribute("data-state");
  }

  function timeLeft(week) {
    var days = week.days_left || 0;
    var hours = week.hours_left || 0;
    var minutes = week.minutes_left || 0;
    var parts = [];
    if (days) parts.push(days + " дн.");
    if (hours) parts.push(hours + " ч.");
    if (!days && minutes) parts.push(minutes + " мин.");
    return parts.length ? parts.join(" ") : "меньше минуты";
  }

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
    el("items-note").textContent = total
      ? "на этой неделе: " + inWeek
      : "список пуст";

    var card = el("drop-value").parentNode;
    el("drop-value").textContent = data.completed ? "выбит" : "не выбит";
    el("drop-note").textContent = data.completed ? "неделя закрыта" : "напоминания активны";
    card.setAttribute("data-done", data.completed ? "1" : "0");

    var button = el("complete");
    button.hidden = false;
    button.textContent = data.completed ? "Снять отметку" : "Отметить";
  }

  function renderItems(data) {
    var list = el("items");
    list.textContent = "";
    if (!data.items.length) {
      list.appendChild(node("li", "empty", "Пока ничего не добавлено"));
      return;
    }
    data.items.forEach(function (item) {
      var row = node("li");
      var heading = node("div", "row-heading");
      var left = node("div");

      var title = node("h3", null, item.item_name);
      if (item.in_week) title.appendChild(node("span", "badge", "эта неделя")).setAttribute("data-state", "week");
      if (item.status === "dropped") {
        var badge = node("span", "badge", "выбит");
        badge.setAttribute("data-state", "dropped");
        title.appendChild(badge);
      }
      left.appendChild(title);

      var meta = [];
      if (item.quality) meta.push(item.quality);
      if (item.goal_name) meta.push("цель: " + item.goal_name);
      meta.push(item.week_start ? "неделя: " + item.week_label : "неделя не выбрана");
      if (item.priority) meta.push("приоритет: " + item.priority);
      left.appendChild(node("p", "row-meta", meta.join(" · ")));

      heading.appendChild(left);
      row.appendChild(heading);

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
      row.appendChild(actions);

      list.appendChild(row);
    });
  }

  function renderGoals(data) {
    var list = el("goal-list");
    var options = el("goal-options");
    list.textContent = "";
    options.textContent = "";
    if (!data.goals.length) {
      list.appendChild(node("li", "empty", "Целей пока нет"));
    }
    data.goals.forEach(function (goal) {
      var chip = node("li");
      chip.appendChild(node("span", "chip-label", goal.name));
      var use = node("button", "chip-use", "выбрать");
      use.type = "button";
      use.addEventListener("click", function () { el("item-goal").value = goal.name; el("item-name").focus(); });
      var remove = node("button", null, "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Удалить цель");
      remove.addEventListener("click", function () { removeRecord("/api/goals/" + goal.id); });
      chip.appendChild(use);
      chip.appendChild(remove);
      list.appendChild(chip);

      var option = node("option");
      option.value = goal.name;
      options.appendChild(option);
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
        picked = {
          name: template.item_name,
          wears: template.wears || [],
          color: template.color || "",
        };
        el("item-name").value = template.item_name;
        if (state) renderQualities(state);
        if (template.quality) el("item-quality").value = template.quality;
        document.getElementById("add").scrollIntoView({ behavior: "smooth" });
        loadPrice();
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
    var list = picked && picked.wears && picked.wears.length ? picked.wears : data.qualities;
    select.textContent = "";
    var none = node("option", null, picked && picked.wears && picked.wears.length ? "Не важно" : "Не важно / кейс");
    none.value = "";
    select.appendChild(none);
    list.forEach(function (quality) {
      var option = node("option", null, quality);
      option.value = quality;
      select.appendChild(option);
    });
    select.value = list.indexOf(current) >= 0 ? current : "";
  }

  // --- поиск по каталогу CS2 ---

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

      button.addEventListener("click", function () { pickItem(item); });
      button.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          pickItem(item);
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

  function pickItem(item) {
    picked = item;
    el("item-name").value = item.name;
    hideResults();
    el("search").value = "";
    if (state) renderQualities(state);
    loadPrice();
  }

  function loadPrice() {
    var name = el("item-name").value.trim();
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
        if (data.ok) {
          var parts = [];
          if (data.lowest) parts.push("от " + data.lowest);
          if (data.median) parts.push("медиана " + data.median);
          if (data.volume) parts.push("объём " + data.volume);
          box.textContent = parts.length ? parts.join(" · ") : "цена не найдена";
        } else {
          box.textContent = "цена не найдена";
        }
      })
      .catch(function () { box.textContent = "цена недоступна"; });
  }

  function renderCatalog(data) {
    var note = el("search-note");
    var catalog = data.catalog || { count: 0 };
    note.hidden = false;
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

  function todayISO() {
    var now = new Date();
    var month = String(now.getMonth() + 1).padStart(2, "0");
    var day = String(now.getDate()).padStart(2, "0");
    return now.getFullYear() + "-" + month + "-" + day;
  }

  function isoFromTs(timestamp) {
    var date = new Date(timestamp * 1000);
    var month = String(date.getMonth() + 1).padStart(2, "0");
    var day = String(date.getDate()).padStart(2, "0");
    return date.getFullYear() + "-" + month + "-" + day;
  }

  function updateWeekHint() {
    var hint = el("week-hint");
    var value = el("item-date").value;
    if (!value) {
      hint.textContent = "неделя определится по дате";
      hint.removeAttribute("data-state");
      return "";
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
    return value;
  }

  function renderReminders(data) {
    el("rem-enabled").checked = !!data.reminders.enabled;
    el("rem-time").value = data.reminders.time || "09:00";
  }

  function render(data) {
    state = data;
    favorites = {};
    data.templates.forEach(function (item) { favorites[item.item_name] = item.id; });
    renderMetrics(data);
    renderItems(data);
    renderGoals(data);
    renderTemplates(data);
    renderQualities(data);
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

  function startEdit(item) {
    editing = item.id;
    picked = null;
    el("item-id").value = String(item.id);
    el("item-name").value = item.item_name;
    el("item-quality").value = item.quality || "";
    el("item-goal").value = item.goal_name || "";
    el("item-date").value = item.week_start ? isoFromTs(item.week_start) : todayISO();
    updateWeekHint();
    el("item-priority").value = item.priority || 0;
    el("price").hidden = true;
    el("submit-item").textContent = "Сохранить";
    el("cancel-edit").hidden = false;
    document.getElementById("add").scrollIntoView({ behavior: "smooth" });
  }

  function resetForm() {
    editing = null;
    picked = null;
    el("item-form").reset();
    el("item-id").value = "";
    el("item-priority").value = "0";
    el("item-date").value = todayISO();
    updateWeekHint();
    el("price").hidden = true;
    el("price").textContent = "";
    hideResults();
    if (state) renderQualities(state);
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

  document.addEventListener("DOMContentLoaded", function () {
    el("item-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var payload = {
        item_name: el("item-name").value.trim(),
        quality: el("item-quality").value,
        goal_name: el("item-goal").value.trim(),
        date: el("item-date").value,
        priority: parseInt(el("item-priority").value, 10) || 0
      };
      if (!payload.item_name) {
        setStatus(el("form-status"), "Введи название предмета.", "error");
        return;
      }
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
    el("item-date").value = todayISO();
    updateWeekHint();
    el("item-name").addEventListener("change", function () {
      picked = null;
      if (state) renderQualities(state);
      loadPrice();
    });

    el("goal-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var name = el("goal-name").value.trim();
      if (!name) return;
      api("/api/goals", { method: "POST", body: { name: name } }).then(function () {
        el("goal-name").value = "";
        return load();
      }).catch(function (error) {
        setStatus(el("form-status"), error.message, "error");
      });
    });

    el("reminder-form").addEventListener("submit", function (event) {
      event.preventDefault();
      api("/api/reminders", {
        method: "POST",
        body: { enabled: el("rem-enabled").checked, time: el("rem-time").value || "09:00" }
      }).then(function (data) {
        setStatus(el("rem-status"), "Сохранено: " + (data.enabled ? "включены" : "выключены") + " в " + data.time, "ok");
        return load();
      }).catch(function (error) {
        setStatus(el("rem-status"), error.message, "error");
      });
    });

    el("complete").addEventListener("click", function () {
      var completed = !(state && state.completed);
      api("/api/week/complete", { method: "POST", body: { completed: completed } }).then(load).catch(function (error) {
        setStatus(el("form-status"), error.message, "error");
      });
    });

    el("refresh").addEventListener("click", load);

    load();
    setInterval(load, 60000);
  });
})();
