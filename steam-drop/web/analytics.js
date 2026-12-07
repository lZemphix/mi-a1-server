(function () {
  "use strict";

  var searchTimer = null;
  var pending = null;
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

  function hideResults() {
    var list = el("search-results");
    list.hidden = true;
    list.textContent = "";
  }

  function render(data) {
    var goal = data.goal;
    el("goal-card").hidden = !goal;
    el("goal-empty").hidden = Boolean(goal);
    if (!goal) return;

    el("goal-name").textContent = goal.item_name;
    var meta = [];
    if (goal.quality) meta.push(goal.quality);
    if (goal.price) meta.push("цена " + money(goal.price));
    el("goal-meta").textContent = meta.join(" · ") || "цена не определена";

    var frame = el("goal-icon");
    frame.textContent = "";
    frame.style.borderColor = goal.color || "";
    if (goal.icon) {
      var img = document.createElement("img");
      img.src = goal.icon;
      img.alt = "";
      frame.appendChild(img);
    }

    el("goal-price").textContent = money(goal.price);
    el("goal-required").textContent = money(goal.required);
    el("goal-earned").textContent = money(data.earned);
    el("goal-remaining").textContent = money(data.remaining);

    var percent = Math.round((data.progress || 0) * 100);
    el("goal-percent").textContent = percent + "%";
    el("goal-fill").style.width = Math.min(100, percent) + "%";
  }

  function load() {
    return api("/api/goal").then(function (data) {
      render(data);
      var connection = el("connection");
      connection.setAttribute("data-state", "ok");
      connection.textContent = "На связи";
      el("updated").textContent = "обновлено " + new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
    }).catch(function (error) {
      var connection = el("connection");
      connection.setAttribute("data-state", "error");
      connection.textContent = "Нет связи";
      el("goal-status").textContent = error.message;
    });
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

      button.addEventListener("click", function () { choose(item); });
      button.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          choose(item);
        }
      });
      row.appendChild(button);
      list.appendChild(row);
    });
    list.hidden = false;
  }

  function choose(item) {
    hideResults();
    el("search").value = "";
    pending = item;
    var wrap = el("goal-quality-wrap");
    var select = el("goal-quality");
    select.textContent = "";
    if (item.wears && item.wears.length) {
      item.wears.forEach(function (wear) {
        var option = node("option", null, wear);
        option.value = wear;
        select.appendChild(option);
      });
      var preferred = item.wears.indexOf("Field-Tested");
      select.value = item.wears[preferred >= 0 ? preferred : 0];
      wrap.hidden = false;
      save(item, select.value);
    } else {
      wrap.hidden = true;
      save(item, "");
    }
  }

  function save(item, quality) {
    el("goal-status").textContent = "считаю цену…";
    api("/api/goal", { method: "POST", body: { item_name: item.name, quality: quality } }).then(function (data) {
      render(data);
      el("goal-status").textContent = data.goal && data.goal.price ? "Цель выбрана." : "Цена не определена — попробуй другое качество.";
    }).catch(function (error) {
      el("goal-status").textContent = error.message;
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    el("search").addEventListener("input", function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(runSearch, 250);
    });
    el("search").addEventListener("keydown", function (event) {
      if (event.key === "Escape") hideResults();
    });
    el("goal-quality").addEventListener("change", function () {
      if (pending) save(pending, el("goal-quality").value);
    });

    el("goal-remove").addEventListener("click", function () {
      if (!window.confirm("Убрать цель?")) return;
      api("/api/goal", { method: "DELETE" }).then(function () {
        el("goal-quality-wrap").hidden = true;
        return load();
      }).catch(function (error) {
        el("goal-status").textContent = error.message;
      });
    });

    load();
  });
})();
