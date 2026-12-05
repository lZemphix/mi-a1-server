"use strict";

const byId = (id) => document.getElementById(id);
const account = byId("account");
const range = byId("range");
const canvas = byId("chart");
const inspector = byId("chart-inspector");
const selection = byId("chart-selection");
const historyHelp = byId("history-help");
const plotLeft = 62;
const plotRightInset = 12;
const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 6 });
const shortMoney = new Intl.NumberFormat("ru", { notation: "compact", maximumFractionDigits: 1 });
const date = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
const axisDate = new Intl.DateTimeFormat("ru", { day: "numeric", month: "short" });
const axisTime = new Intl.DateTimeFormat("ru", { timeStyle: "short" });
const percent = new Intl.NumberFormat("ru", {
  style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const pct = (value) => percent.format(value).replace(/[\s\u00a0\u202f]/g, "");
const signedMoney = new Intl.NumberFormat("ru", {
  minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const kinds = {
  share: "Акция", bond: "Облигация", etf: "Фонд", currency: "Валюта",
  futures: "Фьючерс", option: "Опцион", sp: "Структурная нота",
};
const messages = {
  needs_token: ["Нужен токен Т‑Инвестиций", "Добавь токен «Только чтение», чтобы начать получать снимки портфеля."],
  invalid_token_file: ["Не удалось прочитать токен", "Проверь файл токена на сервере."],
  authentication_failed: ["Банк отклонил токен", "Проверь срок действия и доступ к счёту."],
  read_only_required: ["Нужен токен «Только чтение»", "Текущий токен позволяет работать со счётом с полными правами."],
  unavailable: ["Данные банка временно недоступны", "Если снимок уже был сохранён, он остаётся на странице."],
  tls_error: ["Не удалось проверить сертификат банка", "Сборщик повторит запрос при следующей синхронизации."],
  invalid_response: ["Не удалось разобрать ответ банка", "Последний сохранённый снимок доступен, если он уже есть."],
  internal_error: ["Не удалось завершить сбор", "Последний успешный снимок сохранён."],
  no_accounts: ["Нет доступных открытых счетов", "Проверь, к каким счетам выдан доступ токену."],
  partial: ["Не все счета обновились", "Время последнего успешного снимка указано под заголовком."],
};
let history = [];
let selected = -1;
let pinned = -1;
let rangeStartT = null;
let rangeEndT = null;
let chartFrame = 0;
let sequence = 0;
let currentAccount = "all";

function text(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

function money(value, signed = false) {
  if (!value) return "—";
  const amounts = { minimumFractionDigits: 2, maximumFractionDigits: 2 };
  if (signed) amounts.signDisplay = "exceptZero";
  if (/^[A-Z]{3}$/.test(value.currency)) {
    amounts.style = "currency";
    amounts.currency = value.currency;
  }
  const formatted = new Intl.NumberFormat("ru", amounts).format(Number(value.value));
  return formatted.replace(/\s*₽/g, "₽");
}

function metric(id, display, trend) {
  const node = byId(id);
  node.textContent = display;
  const value = Number(trend);
  node.dataset.trend = value > 0 ? "positive" : value < 0 ? "negative" : "";
}

function drawChart() {
  if (!history.length || canvas.hidden) return;
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  const pixelsWide = Math.floor(width * scale);
  const pixelsHigh = Math.floor(height * scale);
  if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
  if (canvas.height !== pixelsHigh) canvas.height = pixelsHigh;
  const context = canvas.getContext("2d");
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, width, height);
  const colors = getComputedStyle(canvas);
  const amounts = history.map((item) => Number(item[1]));
  const low = Math.min(...amounts);
  const high = Math.max(...amounts);
  const margin = Math.max((high - low) * 0.12, Math.abs(high) * 0.0005, 1);
  const minimum = low - margin;
  const maximum = high + margin;
  const left = plotLeft;
  const right = width - plotRightInset;
  const top = 16;
  const bottom = height - 30;
  const first = history[0][0];
  const last = history.at(-1)[0];
  const x = (time) => last === first ? (left + right) / 2 : left + (right - left) * (time - first) / (last - first);
  const y = (value) => bottom - (bottom - top) * (value - minimum) / (maximum - minimum);
  context.font = "13px system-ui";
  context.textBaseline = "middle";
  context.fillStyle = colors.getPropertyValue("--muted").trim();
  context.strokeStyle = colors.getPropertyValue("--border").trim();
  context.lineWidth = 1;
  for (let line = 0; line < 4; line += 1) {
    const value = minimum + line * (maximum - minimum) / 3;
    const heightOnChart = y(value);
    context.beginPath();
    context.moveTo(left, heightOnChart);
    context.lineTo(right, heightOnChart);
    context.stroke();
    context.fillText(shortMoney.format(value), 0, heightOnChart, left - 8);
  }
  context.textBaseline = "top";
  const axis = last > first && last - first < 86_400 ? axisTime : axisDate;
  context.fillText(axis.format(first * 1000), left, bottom + 8);
  if (last > first) {
    const endLabel = axis.format(last * 1000);
    context.fillText(endLabel, right - context.measureText(endLabel).width, bottom + 8);
  }
  const accent = colors.getPropertyValue("--accent").trim();
  const rising = amounts[amounts.length - 1] >= amounts[0];
  const lineColor = rising ? "#2f7d4f" : accent;
  context.strokeStyle = lineColor;
  context.fillStyle = lineColor;
  context.lineWidth = 2;
  context.beginPath();
  if (history.length === 1) {
    context.arc(x(first), y(amounts[0]), 4, 0, 2 * Math.PI);
    context.fill();
  } else {
    context.moveTo(x(first), y(amounts[0]));
    for (let index = 1; index < history.length; index += 1) {
      context.lineTo(x(history[index][0]), y(amounts[index]));
    }
    context.stroke();
  }

  if (rangeStartT != null) {
    const startX = x(rangeStartT);
    context.save();
    context.strokeStyle = colors.getPropertyValue("--accent").trim();
    context.lineWidth = 1;
    context.setLineDash([4, 4]);
    context.beginPath();
    context.moveTo(startX, top);
    context.lineTo(startX, bottom);
    context.stroke();
    if (rangeEndT != null) {
      const endX = x(rangeEndT);
      context.beginPath();
      context.moveTo(endX, top);
      context.lineTo(endX, bottom);
      context.stroke();
    }
    context.restore();
  }

  if (selected >= 0) {
    const pointX = x(history[selected][0]);
    const pointY = y(amounts[selected]);
    context.save();
    context.strokeStyle = colors.getPropertyValue("--muted").trim();
    context.lineWidth = 1;
    context.setLineDash([4, 4]);
    context.beginPath();
    context.moveTo(pointX, top);
    context.lineTo(pointX, bottom);
    context.stroke();
    context.restore();
    context.strokeStyle = colors.getPropertyValue("--card").trim();
    context.lineWidth = 2;
    context.beginPath();
    context.arc(pointX, pointY, 5, 0, 2 * Math.PI);
    context.fill();
    context.stroke();
  }
}

function queueChart() {
  if (chartFrame) return;
  chartFrame = requestAnimationFrame(() => {
    chartFrame = 0;
    drawChart();
  });
}

function updateSelection() {
  inspector.hidden = history.length === 0;
  const start = history.findIndex(([time]) => time === rangeStartT);
  const end = history.findIndex(([time]) => time === rangeEndT);
  if (start >= 0 && end >= 0) {
    const from = history[start];
    const to = history[end];
    const delta = to[1] - from[1];
    const ratio = from[1] ? delta / from[1] : null;
    historyHelp.hidden = true;
    selection.hidden = false;
    const label = `${date.format(from[0] * 1000)} — ${date.format(to[0] * 1000)} · `
      + `${signedMoney.format(delta)} ₽ (${pct(ratio)})`;
    if (selection.textContent !== label) selection.textContent = label;
    return;
  }
  const point = history[selected];
  historyHelp.hidden = Boolean(point);
  selection.hidden = !point;
  const label = point ? `${date.format(point[0] * 1000)} · ${money({ value: point[1], currency: "RUB" })}` : "";
  if (selection.textContent !== label) selection.textContent = label;
}

function clearRange() {
  rangeStartT = null;
  rangeEndT = null;
}

function setRangeTimes(t1, t2) {
  if (t1 == null || t2 == null) return;
  let a = t1;
  let b = t2;
  if (a > b) {
    const swap = a;
    a = b;
    b = swap;
  }
  rangeStartT = a;
  rangeEndT = b;
  selected = history.findIndex(([time]) => time === b);
  pinned = selected;
  updateSelection();
  queueChart();
}

function handleTap(clientX) {
  const index = pointAt(clientX);
  const time = history[index]?.[0];
  if (time == null) return;
  if (rangeStartT == null || rangeEndT != null) {
    rangeStartT = time;
    rangeEndT = null;
    selected = index;
  } else {
    setRangeTimes(rangeStartT, time);
    return;
  }
  pinned = selected;
  updateSelection();
  queueChart();
}

function selectPoint(index) {
  if (selected === index) return;
  selected = index;
  updateSelection();
  queueChart();
}

function pointAt(clientX) {
  if (history.length <= 1) return history.length - 1;
  const { left, width } = canvas.getBoundingClientRect();
  const fraction = (clientX - left - plotLeft) / (width - plotLeft - plotRightInset);
  const first = history[0][0];
  const last = history.at(-1)[0];
  const target = first + (last - first) * Math.max(0, Math.min(1, fraction));
  let low = 0;
  let high = history.length - 1;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (history[middle][0] < target) low = middle + 1;
    else high = middle;
  }
  return low > 0 && target - history[low - 1][0] <= history[low][0] - target ? low - 1 : low;
}

function positionInstrument(item) {
  const cell = document.createElement("td");
  const identity = document.createElement("div");
  identity.className = "instrument";
  const initials = Array.from(item.ticker || item.name || "").slice(0, 2).join("").toUpperCase() || "·";
  const fallback = text("span", initials, "instrument-logo instrument-placeholder");
  fallback.setAttribute("aria-hidden", "true");
  if (item.logo) {
    const logo = document.createElement("img");
    logo.className = "instrument-logo";
    logo.alt = "";
    logo.decoding = "async";
    logo.addEventListener("error", () => logo.replaceWith(fallback), { once: true });
    logo.src = `data:image/png;base64,${item.logo}`;
    identity.append(logo);
  } else {
    identity.append(fallback);
  }
  const label = text("div", item.name || item.ticker || "Название недоступно", "instrument-label");
  if (item.rating) {
    label.dataset.band = item.rating <= 250 ? "red" : item.rating <= 500 ? "orange" : item.rating <= 750 ? "yellow" : "green";
  }
  if (!item.ticker && !item.name && item.instrument) label.title = item.instrument;
  if (item.ticker && item.name) label.append(text("span", item.ticker, "instrument-name"));
  identity.append(label);
  cell.append(identity);
  return cell;
}

function positionPL(item) {
  const current = item.price;
  const average = positionMode === "today" ? item.open_price : item.average_price;
  if (!current || !average) return null;
  const quantity = Number(item.quantity) || 0;
  const base = Number(average.value);
  if (!base) return null;
  const diff = Number(current.value) - base;
  return { value: diff * quantity, currency: current.currency, ratio: diff / base };
}

const plNumber = new Intl.NumberFormat("ru", {
  minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const plainNumber = new Intl.NumberFormat("ru", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

let positionRows = [];
let positionFilter = "";
let positionMode = "all";
let positionSort = { key: "", dir: 1 };

const KIND_ORDER = { share: 1, bond: 2, etf: 3, currency: 4, futures: 5, option: 6, sp: 7 };

function defaultCompare(a, b) {
  const rankA = KIND_ORDER[a.kind] ?? 99;
  const rankB = KIND_ORDER[b.kind] ?? 99;
  if (rankA !== rankB) return rankA - rankB;
  const nameA = (a.name || a.ticker || "").toLowerCase();
  const nameB = (b.name || b.ticker || "").toLowerCase();
  if (nameA < nameB) return -1;
  if (nameA > nameB) return 1;
  return 0;
}

function positionSortValue(item, key) {
  switch (key) {
    case "instrument": return (item.ticker || item.name || item.instrument || "").toLowerCase();
    case "kind": return kinds[item.kind] || item.kind || "";
    case "quantity": return Number(item.quantity) || 0;
    case "price": return (Number(item.price?.value) || 0) * (Number(item.quantity) || 0);
    case "yoc": return item.yoc_current ? Number(item.yoc_current) : (item.yoc ? Number(item.yoc) : Number.NEGATIVE_INFINITY);
    case "rating": return item.rating != null ? Number(item.rating) : Number.NEGATIVE_INFINITY;
    case "pl": return positionPL(item)?.value ?? Number.NEGATIVE_INFINITY;
    default: return "";
  }
}

function renderPositions() {
  const table = byId("positions-table");
  const empty = byId("positions-empty");
  const hasAny = positionRows.length > 0;
  table.hidden = !hasAny;
  empty.hidden = hasAny;
  empty.textContent = positionRows.length ? "Ничего не найдено" : "Пока нет снимка";

  let list = positionRows;
  if (positionFilter) {
    list = list.filter((item) => [item.ticker, item.name, item.instrument, kinds[item.kind] || item.kind]
      .filter(Boolean).join(" ").toLowerCase().includes(positionFilter));
  }
  if (positionSort.key) {
    const { key, dir } = positionSort;
    list = list.slice().sort((a, b) => {
      const va = positionSortValue(a, key);
      const vb = positionSortValue(b, key);
      if (va < vb) return -dir;
      if (va > vb) return dir;
      return 0;
    });
  } else {
    list = list.slice().sort(defaultCompare);
  }
  const count = byId("position-count");
  if (count) count.textContent = list.length ? number.format(list.length) : "";

  const headings = table.querySelectorAll("th");
  headings.forEach((th) => {
    if (th.dataset.sort === positionSort.key) th.setAttribute("aria-sort", positionSort.dir > 0 ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  });

  byId("positions").replaceChildren(...list.map((item) => {
    const row = document.createElement("tr");
    row.setAttribute("role", "row");
    const profit = positionPL(item);
    const priceCell = text("td", "");
    const average = item.average_price;
    const quantity = Number(item.quantity) || 0;
    const isCash = item.kind === "currency" && Number(item.price?.value) === 1;
    const currentValue = item.price ? Number(item.price.value) * quantity : null;
    const averageValue = average ? Number(average.value) * quantity : null;
    const priceValue = text("div", "", "price-value");
    if (isCash) {
      priceValue.textContent = money({ value: item.quantity, currency: item.price.currency });
    } else if (currentValue != null && averageValue != null) {
      priceValue.append(text("span", money({ value: currentValue, currency: item.price.currency }), "price-main"));
      priceValue.append(text("span", ` (${plainNumber.format(averageValue)})`, "yoc-cur"));
    } else if (currentValue != null) {
      priceValue.textContent = money({ value: currentValue, currency: item.price.currency });
    } else {
      priceValue.textContent = "—";
    }
    priceCell.append(priceValue);
    if (profit && profit.ratio) {
      const line = text("div", `${plNumber.format(profit.value)}₽ (${pct(profit.ratio)})`, "price-pl");
      line.dataset.trend = profit.value > 0 ? "positive" : profit.value < 0 ? "negative" : "";
      priceCell.append(line);
    }
    const yocMain = item.yoc_current || item.yoc;
    const yocCell = text("td", "");
    if (yocMain) {
      yocCell.append(text("span", pct(Number(yocMain)), "yoc-main"));
      if (item.yoc && item.yoc !== yocMain) {
        yocCell.append(text("span", ` (${pct(Number(item.yoc))})`, "yoc-cur"));
      }
    } else {
      yocCell.textContent = "—";
    }
    const ratingCell = text("td", item.rating ? number.format(item.rating) : "—");
    const cells = [positionInstrument(item), text("td", kinds[item.kind] || item.kind || "—"),
      text("td", number.format(Number(item.quantity))), yocCell, ratingCell, priceCell];
    cells.forEach((cell, index) => {
      cell.setAttribute("role", "cell");
      const label = text("small", headings[index].textContent, "record-label");
      label.setAttribute("aria-hidden", "true");
      const value = text("div", "", "record-value");
      value.append(...cell.childNodes);
      cell.append(label, value);
    });
    row.append(...cells);
    return row;
  }));
}

function setPositions(portfolio) {
  positionRows = portfolio?.positions ?? [];
  renderPositions();
}

function update(data) {
  const portfolio = data.portfolio;
  const state = data.sync.state === "ready" && data.account?.error ? data.account.error : data.sync.state;
  byId("account-label").hidden = data.accounts.length === 0;
  const accountOptions = data.accounts.map((item) => {
    const option = text("option", item.name);
    option.value = item.id;
    return option;
  });
  if (data.accounts.length > 1) {
    const all = text("option", "Все счета");
    all.value = "all";
    accountOptions.unshift(all);
  }
  account.replaceChildren(...accountOptions);
  const allOption = account.querySelector('option[value="all"]');
  const fallback = allOption ? "all" : (data.account ? data.account.id : "");
  account.value = account.querySelector(`option[value="${currentAccount}"]`) ? currentAccount : fallback;
  currentAccount = account.value;

  const notice = messages[state];
  byId("notice").hidden = !notice;
  if (notice) {
    byId("notice-title").textContent = notice[0];
    byId("notice-body").textContent = notice[1];
  }
  const stale = portfolio && Date.now() - portfolio.captured * 1000 > 30 * 60 * 1000;
  const connection = byId("connection");
  connection.dataset.state = notice || stale ? "error" : portfolio ? "ready" : "waiting";
  connection.textContent = stale ? "Снимок устарел" : notice ? notice[0] : portfolio ? "Данные обновляются" : "Ожидаем снимок";
  byId("updated").textContent = portfolio ? `Снимок от ${date.format(portfolio.captured * 1000)}` : "Т‑Инвестиции";

  metric("total", money(portfolio?.total));
  const expected = portfolio?.expected_yield;
  metric("yield", expected == null ? "—" : pct(Number(expected) / 100), expected);
  const delta = data.delta === null ? null : { value: data.delta, currency: "RUB" };
  metric("delta", money(delta, true), data.delta);
  const selectedTime = history[selected]?.[0];
  const pinnedTime = history[pinned]?.[0];
  history = data.history;
  if (rangeStartT != null && !history.some(([time]) => time === rangeStartT)) rangeStartT = null;
  if (rangeEndT != null && !history.some(([time]) => time === rangeEndT)) rangeEndT = null;
  selected = history.findIndex(([time]) => time === selectedTime);
  pinned = history.findIndex(([time]) => time === pinnedTime);
  canvas.hidden = history.length === 0;
  byId("history-empty").hidden = history.length > 0;
  byId("history-empty").textContent = portfolio ? "За выбранный период снимков нет." : "История начнётся с первого снимка.";
  const caption = byId("history-caption");
  if (history.length === 1) {
    caption.textContent = `Первый снимок ${date.format(history[0][0] * 1000)}. Следующие сохраняются каждые 15 минут.`;
  } else {
    caption.textContent = history.length ? `${date.format(history[0][0] * 1000)} — ${date.format(history.at(-1)[0] * 1000)}` : "";
  }
  updateSelection();
  queueChart();
  setTimeout(queueChart, 80);

  const categories = portfolio?.categories ?? [];
  byId("composition").replaceChildren(...categories.map((item) => {
    const row = document.createElement("li");
    row.append(text("span", item.label), text("span", money(item)));
    return row;
  }));
  if (categories.length === 0) {
    byId("composition").append(text("li", portfolio ? "В отчёте нет сумм по классам" : "Пока нет снимка", "muted"));
  }
  setPositions(portfolio);
}

async function load() {
  const current = ++sequence;
  const period = range.options[range.selectedIndex]?.textContent.trim() || "период";
  byId("delta-label").textContent = "Изменение стоимости за " + period;
  const params = new URLSearchParams({ days: range.value });
  params.set("account", account.value || "all");
  try {
    const response = await fetch(`/api/portfolio?${params}`, { signal: AbortSignal.timeout(6000) });
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) throw new Error("Dashboard request failed");
    const data = await response.json();
    if (current === sequence) update(data);
  } catch {
    if (current !== sequence) return;
    const connection = byId("connection");
    connection.dataset.state = "error";
    connection.textContent = "Нет связи с дашбордом";
  }
}

range.addEventListener("change", load);
account.addEventListener("change", () => {
  currentAccount = account.value;
  pinned = -1;
  selectPoint(-1);
  load();
});
const positionFilterInput = byId("position-filter");
if (positionFilterInput) {
  positionFilterInput.addEventListener("input", () => {
    positionFilter = positionFilterInput.value.trim().toLowerCase();
    renderPositions();
  });
}
document.querySelectorAll(".seg-btn").forEach((button) => {
  button.addEventListener("click", () => {
    positionMode = button.dataset.mode;
    document.querySelectorAll(".seg-btn").forEach((item) => item.classList.toggle("is-active", item === button));
    renderPositions();
  });
});
document.querySelectorAll("#positions-table th[data-sort]").forEach((th) => {
  const sort = () => {
    const key = th.dataset.sort;
    if (positionSort.key !== key) positionSort = { key, dir: 1 };
    else if (positionSort.dir > 0) positionSort = { key, dir: -1 };
    else positionSort = { key: "", dir: 1 };
    renderPositions();
  };
  th.addEventListener("click", sort);
  th.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      sort();
    }
  });
});
document.querySelectorAll(".th-help").forEach((el) => el.addEventListener("click", (event) => event.stopPropagation()));
const activePointers = new Map();
let touchStartX = 0;
let touchStartY = 0;
let touchMoved = false;
let touchMulti = false;
let lastTouchAt = 0;

canvas.addEventListener("pointerdown", (event) => {
  if (event.pointerType === "touch") {
    activePointers.set(event.pointerId, event.clientX);
    touchStartX = event.clientX;
    touchStartY = event.clientY;
    touchMoved = false;
    if (activePointers.size >= 2) {
      touchMulti = true;
      const xs = [...activePointers.values()].slice(0, 2);
      setRangeTimes(history[pointAt(xs[0])]?.[0], history[pointAt(xs[1])]?.[0]);
    }
  }
});
canvas.addEventListener("pointermove", (event) => {
  if (event.pointerType === "touch") {
    if (activePointers.has(event.pointerId)) activePointers.set(event.pointerId, event.clientX);
    if (touchMulti && activePointers.size >= 2) {
      const xs = [...activePointers.values()].slice(0, 2);
      setRangeTimes(history[pointAt(xs[0])]?.[0], history[pointAt(xs[1])]?.[0]);
    }
    if (Math.abs(event.clientX - touchStartX) > 10 || Math.abs(event.clientY - touchStartY) > 10) touchMoved = true;
  } else if (rangeEndT == null) {
    selectPoint(pointAt(event.clientX));
  }
});
canvas.addEventListener("pointerup", (event) => {
  if (event.pointerType === "touch") {
    const wasMulti = touchMulti;
    activePointers.delete(event.pointerId);
    if (activePointers.size < 2) touchMulti = false;
    lastTouchAt = Date.now();
    if (!wasMulti && !touchMoved) handleTap(event.clientX);
  }
});
canvas.addEventListener("pointercancel", (event) => {
  if (event.pointerType === "touch") {
    activePointers.delete(event.pointerId);
    if (activePointers.size < 2) touchMulti = false;
  }
});
canvas.addEventListener("pointerleave", (event) => {
  if (event.pointerType !== "touch" && rangeEndT == null) selectPoint(pinned);
});
canvas.addEventListener("click", (event) => {
  if (Date.now() - lastTouchAt < 500) return;
  handleTap(event.clientX);
});
canvas.addEventListener("dblclick", (event) => {
  if (Date.now() - lastTouchAt < 500) return;
  clearRange();
  pinned = -1;
  selectPoint(-1);
});
canvas.addEventListener("focus", () => {
  if (selected < 0) selectPoint(history.length - 1);
});
canvas.addEventListener("keydown", (event) => {
  if (!history.length) return;
  const last = history.length - 1;
  const current = selected < 0 ? last : selected;
  const keys = {
    ArrowLeft: Math.max(current - 1, 0),
    ArrowRight: Math.min(current + 1, last),
    Home: 0,
    End: last,
    Escape: -1,
  };
  if (!Object.hasOwn(keys, event.key)) return;
  event.preventDefault();
  pinned = keys[event.key];
  selectPoint(pinned);
});
new ResizeObserver(queueChart).observe(canvas);
setInterval(load, 60_000);
load();
