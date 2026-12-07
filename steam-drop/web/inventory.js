(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };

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

  function row(item) {
    var line = node("li", "drop-row");

    var frame = node("span", "row-icon");
    if (item.color) frame.style.borderColor = item.color;
    if (item.icon) {
      var icon = document.createElement("img");
      icon.src = item.icon;
      icon.alt = "";
      icon.loading = "lazy";
      frame.appendChild(icon);
    }
    line.appendChild(frame);

    var body = node("div", "row-body");
    body.appendChild(node("h3", null, item.item_name));

    var meta = [];
    if (item.account_name) meta.push(item.account_name);
    if (item.quality) meta.push(item.quality);
    if (item.price) meta.push(money(item.price));
    body.appendChild(node("p", "row-meta", meta.join(" · ") || "—"));

    line.appendChild(body);
    return line;
  }

  function render(items) {
    var groups = el("inv-groups");
    groups.textContent = "";

    if (!items.length) {
      el("inv-summary").textContent = "Пока ничего не выбито.";
      return;
    }

    var total = 0;
    var byWeek = {};
    var order = [];
    items.forEach(function (item) {
      var key = item.week_start ? item.week_label : "без недели";
      if (!byWeek[key]) {
        byWeek[key] = { label: key, sum: 0, items: [] };
        order.push(key);
      }
      byWeek[key].items.push(item);
      if (item.price) {
        byWeek[key].sum += Number(item.price);
        total += Number(item.price);
      }
    });

    el("inv-summary").textContent = "Всего предметов: " + items.length + " · сумма " + money(total);

    order.forEach(function (key) {
      var group = byWeek[key];
      var block = node("div", "inv-group");

      var head = node("div", "inv-head");
      head.appendChild(node("h3", null, group.label));
      head.appendChild(node("span", "inv-sum", money(group.sum)));
      block.appendChild(head);

      var list = node("ul", "rows");
      group.items.forEach(function (item) { list.appendChild(row(item)); });
      block.appendChild(list);

      groups.appendChild(block);
    });
  }

  function load() {
    var connection = el("connection");
    fetch("/api/items")
      .then(function (response) { return response.json(); })
      .then(function (items) {
        render(items);
        connection.setAttribute("data-state", "ok");
        connection.textContent = "На связи";
        el("updated").textContent = "обновлено " + new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
      })
      .catch(function () {
        connection.setAttribute("data-state", "error");
        connection.textContent = "Нет связи";
        el("inv-summary").textContent = "Не удалось загрузить инвентарь.";
      });
  }

  document.addEventListener("DOMContentLoaded", load);
})();
