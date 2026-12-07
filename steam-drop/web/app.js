(function () {
  "use strict";

  var state = null;
  var editing = null;
  var selected = [];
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
    if (value === null || value === undefined || value === "") return "—";
    var number = Number(value);
    if (!isFinite(number)) return "—";
    var parts = number.toFixed(2).split(".");
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return parts.join(".") + " ₽";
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

  // --- метрики и списки ---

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
  }

  function renderItems(data) {
    var list = el("items");
    var note = el("drops-note");
    list.textContent = "";
    if (!data.items.length) {
      note.hidden = true;
      list.appendChild(node("li", "empty", "Пока ничего не добавлено"));
      return;
    }
    var visible = data.items.slice(0, 5);
    note.hidden = data.items.length <= 5;
    note.textContent = data.items.length > 5 ? "показаны последние 5 из " + data.items.length : "";
    visible.forEach(function (item) {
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
      var title = node("h3", null, item.item_name);
      if (item.in_week) {
        var weekBadge = node("span", "badge", "эта неделя");
        weekBadge.setAttribute("data-state", "week");
        title.appendChild(weekBadge);
      }
      body.appendChild(title);

      var meta = [];
      if (item.account_name) meta.push(item.account_name);
      if (item.quality) meta.push(item.quality);
      meta.push(item.week_start ? "неделя: " + item.week_label : "неделя не выбрана");
      if (item.price) meta.push(money(item.price));
      body.appendChild(node("p", "row-meta", meta.join(" · ")));

      var actions = node("div", "row-actions row-actions--side");
      var edit = node("button", null, "✎");
      edit.type = "button";
      edit.title = "Изменить";
      edit.setAttribute("aria-label", "Изменить");
      edit.addEventListener("click", function () { startEdit(item); });
      var remove = node("button", null, "🗑");
      remove.type = "button";
      remove.title = "Удалить";
      remove.setAttribute("aria-label", "Удалить");
      remove.addEventListener("click", function () { removeItem(item); });
      actions.appendChild(edit);
      actions.appendChild(remove);

      row.appendChild(body);
      row.appendChild(actions);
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
          icon: template.icon || "",
          kind: template.kind || ""
        });
        if (template.quality) {
          var select = document.querySelector('.pairs select[data-index="0"]');
          if (select) {
            select.value = template.quality;
            loadPrice(0);
          }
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
  }

  // --- выбранные предметы (до двух) ---

  function renderSelected() {
    var list = el("picked-list");
    list.textContent = "";
    if (!selected.length) {
      list.appendChild(node("li", "empty", "Предмет не выбран — найди его в поиске выше"));
    }
    selected.forEach(function (item, index) {
      var row = node("li", "picked-item");
      var frame = node("span", "picked-icon");
      if (item.color) frame.style.borderColor = item.color;
      if (item.icon) {
        var img = document.createElement("img");
        img.src = item.icon;
        img.alt = "";
        frame.appendChild(img);
      }
      row.appendChild(frame);
      row.appendChild(node("span", "picked-name", item.name));
      var remove = node("button", null, "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Убрать предмет");
      remove.addEventListener("click", function () { removeSelected(index); });
      row.appendChild(remove);
      list.appendChild(row);
    });
    renderPairs();
  }

  function renderPairs() {
    var box = el("pairs");
    box.textContent = "";
    box.hidden = !selected.length;
    box.setAttribute("data-count", String(selected.length));
    if (!selected.length) return;

    selected.forEach(function (item, index) {
      var pair = node("div", "pair");

      var label = node("label", null, "Качество");
      var select = document.createElement("select");
      select.setAttribute("data-index", String(index));

      var wears = item.wears || [];
      if (item.kind === "crate" || !wears.length) {
        var fixed = node("option", null, item.kind === "crate" ? "Кейс — без качества" : "Не важно");
        fixed.value = "";
        select.appendChild(fixed);
        select.disabled = true;
      } else {
        var none = node("option", null, "Не важно");
        none.value = "";
        select.appendChild(none);
        wears.forEach(function (wear) {
          var option = node("option", null, wear);
          option.value = wear;
          select.appendChild(option);
        });
        if (item.quality) select.value = item.quality;
        select.addEventListener("change", function () { loadPrice(index); });
      }
      label.appendChild(select);
      pair.appendChild(label);

      var price = node("p", "price", "смотрю цену…");
      price.setAttribute("data-price", String(index));
      pair.appendChild(price);

      box.appendChild(pair);
      loadPrice(index);
    });
  }

  function qualityOf(index) {
    var select = document.querySelector('.pairs select[data-index="' + index + '"]');
    return select ? select.value : "";
  }

  function loadPrice(index) {
    var item = selected[index];
    var box = document.querySelector('.pairs .price[data-price="' + index + '"]');
    if (!item || !box) return;
    box.hidden = false;
    box.textContent = "смотрю цену…";
    fetch("/api/price?name=" + encodeURIComponent(item.name) + "&quality=" + encodeURIComponent(qualityOf(index)))
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) {
          box.textContent = "цена не найдена";
          return;
        }
        var parts = [];
        if (data.lowest_value != null) parts.push("от " + money(data.lowest_value));
        else if (data.lowest) parts.push("от " + data.lowest);
        if (data.median_value != null) parts.push("медиана " + money(data.median_value));
        if (data.volume) parts.push("объём " + data.volume);
        box.textContent = parts.length ? parts.join(" · ") : "цена не найдена";
      })
      .catch(function () { box.textContent = "цена недоступна"; });
  }

  function selectItem(item) {
    hideResults();
    el("search").value = "";

    if (editing) {
      selected = [item];
      renderSelected();
      return;
    }
    if (selected.some(function (current) { return current.name === item.name; })) {
      return;
    }
    if (selected.length >= 2) {
      setStatus(el("form-status"), "Можно добавить не больше двух предметов.", "error");
      return;
    }
    selected.push(item);
    setStatus(el("form-status"), "");
    renderSelected();
  }

  function removeSelected(index) {
    selected.splice(index, 1);
    renderSelected();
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

  // --- данные ---

  function render(data) {
    state = data;
    favorites = {};
    data.templates.forEach(function (item) { favorites[item.item_name] = item.id; });
    renderMetrics(data);
    renderItems(data);
    renderTemplates(data);
    renderAccounts(data);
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

  // --- действия ---

  function startEdit(item) {
    editing = item.id;
    selected = [{
      name: item.item_name,
      wears: item.wears || [],
      color: item.color || "",
      icon: item.icon || "",
      kind: item.kind || "",
      quality: item.quality || ""
    }];
    el("item-id").value = String(item.id);
    if (item.account_id) el("item-account").value = String(item.account_id);
    else if (el("item-account").options.length) el("item-account").selectedIndex = 0;
    el("item-date").value = item.week_start ? isoFromTs(item.week_start) : todayISO();
    updateWeekHint();
    el("submit-item").textContent = "Сохранить";
    el("cancel-edit").hidden = false;
    renderSelected();
    document.getElementById("add").scrollIntoView({ behavior: "smooth" });
  }

  function resetForm() {
    editing = null;
    selected = [];
    el("item-form").reset();
    el("item-id").value = "";
    el("item-date").value = todayISO();
    if (state) renderAccounts(state);
    renderSelected();
    updateWeekHint();
    hideResults();
    el("submit-item").textContent = "Добавить";
    el("cancel-edit").hidden = true;
    setStatus(el("form-status"), "");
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
      if (!selected.length) {
        setStatus(el("form-status"), "Сначала выбери предмет в поиске.", "error");
        return;
      }
      var items = selected.map(function (item, index) {
        return { item_name: item.name, quality: qualityOf(index) };
      });
      var accountId = el("item-account").value ? parseInt(el("item-account").value, 10) : null;
      var request = editing
        ? api("/api/items/" + editing, {
            method: "PUT",
            body: { item_name: items[0].item_name, quality: items[0].quality, account_id: accountId, date: el("item-date").value }
          })
        : api("/api/items", {
            method: "POST",
            body: { items: items, account_id: accountId, date: el("item-date").value }
          });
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
    el("item-date").addEventListener("change", updateWeekHint);
    el("item-date").addEventListener("input", updateWeekHint);
    el("item-date").max = todayISO();

    el("complete").addEventListener("click", function () {
      var completed = !(state && state.completed);
      api("/api/week/complete", { method: "POST", body: { completed: completed } }).then(load).catch(function (error) {
        setStatus(el("form-status"), error.message, "error");
      });
    });

    el("refresh").addEventListener("click", load);
    document.addEventListener("settings:changed", load);

    el("item-date").value = todayISO();
    updateWeekHint();
    renderSelected();
    load();
    setInterval(load, 60000);
  });
})();
