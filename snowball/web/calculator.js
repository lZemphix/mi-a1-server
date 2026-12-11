const API = "/api/portfolio";
const $ = s => document.querySelector(s);
const AFTER_OUTPUTS = ["#afterAvg", "#afterTotalQty", "#afterSum", "#afterChange"];
const NEED_OUTPUTS = ["#needQty", "#needSum", "#needTotalQty", "#needAvg", "#needChange"];
let positions = [];
let lastBuyInput = "qty";

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
function money(v) {
  return Number(v).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function qtyText(v) {
  return Number.isInteger(v) ? Number(v).toLocaleString("ru-RU") : money(v);
}
function pctText(v) {
  return (v > 0 ? "+" : "") + money(v) + "%";
}
function inputNumber(selector) {
  const el = $(selector);
  const value = el ? el.value.trim().replace(/\s+/g, "").replace(",", ".") : "";
  const number = parseFloat(value);
  return Number.isFinite(number) && number > 0 ? number : NaN;
}
function selectedPosition() {
  const sel = $("#instrument");
  return sel && sel.value ? positions.find(x => x.instrument === sel.value) : null;
}
function positionNums(p) {
  return {
    qty: parseFloat(p.quantity || 0),
    avg: parseFloat(p.average_price.value || 0),
    price: parseFloat(p.price.value || 0),
  };
}
function setDash(ids) {
  ids.forEach(id => { const el = $(id); if (el) el.textContent = "—"; });
}
function wholeOnly() {
  const el = $("#wholeShares");
  return !el || el.checked;
}
function instrumentText(p) {
  return p ? `${p.ticker || p.instrument} — ${p.name || ""}` : "Выберите бумагу";
}
function logoElement(p) {
  const initials = Array.from(p.ticker || p.name || p.instrument || "").slice(0, 2).join("").toUpperCase() || "·";
  const fallback = document.createElement("span");
  fallback.className = "instrument-logo instrument-placeholder";
  fallback.textContent = initials;
  if (!p.logo) return fallback;
  const logo = document.createElement("img");
  logo.className = "instrument-logo";
  logo.alt = "";
  logo.decoding = "async";
  logo.addEventListener("error", () => logo.replaceWith(fallback), { once: true });
  logo.src = `data:image/png;base64,${p.logo}`;
  return logo;
}
function renderInstrumentButton(p) {
  const logoBox = $("#instrumentButtonLogo");
  const text = $("#instrumentButtonText");
  const button = $("#instrumentButton");
  if (logoBox) logoBox.replaceChildren(p ? logoElement(p) : document.createElement("span"));
  if (text) text.textContent = p ? instrumentText(p) : "Выберите бумагу";
  if (button) button.disabled = !p && !positions.length;
}
function syncInstrumentList() {
  const sel = $("#instrument");
  const value = sel ? sel.value : "";
  document.querySelectorAll(".instrument-option").forEach(option => {
    const selected = option.dataset.value === value;
    option.setAttribute("aria-selected", selected ? "true" : "false");
    option.classList.toggle("is-selected", selected);
  });
}
function buildInstrumentList() {
  const list = $("#instrumentList");
  if (!list) return;
  list.replaceChildren();
  positions.forEach(p => {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "instrument-option";
    option.setAttribute("role", "option");
    option.dataset.value = p.instrument;
    const label = document.createElement("span");
    label.className = "instrument-option-text";
    label.textContent = instrumentText(p);
    option.append(logoElement(p), label);
    option.addEventListener("click", () => selectInstrument(p.instrument));
    list.append(option);
  });
  syncInstrumentList();
}
function setListOpen(open) {
  const list = $("#instrumentList");
  const button = $("#instrumentButton");
  if (!list || !button) return;
  list.hidden = !open;
  button.setAttribute("aria-expanded", open ? "true" : "false");
  button.classList.toggle("is-open", open);
  if (open) {
    const current = list.querySelector('[aria-selected="true"]') || list.firstElementChild;
    if (current) current.focus({ preventScroll: true });
  }
}
function selectInstrument(value) {
  const sel = $("#instrument");
  if (!sel) return;
  sel.value = value;
  renderInstrumentButton(selectedPosition());
  syncInstrumentList();
  setListOpen(false);
  sel.dispatchEvent(new Event("change"));
}

async function load() {
  const r = await fetch(API);
  if (!r.ok) {
    $("#calcStatus").textContent = "Не удалось загрузить портфель (" + r.status + ")";
    return;
  }
  const data = await r.json();
  const raw = (data.portfolio && data.portfolio.positions) || [];
  positions = raw.filter(p =>
    p.instrument &&
    p.kind !== "currency" &&
    parseFloat(p.quantity || 0) > 0 &&
    p.price && p.price.value &&
    p.average_price && p.average_price.value
  );
  const sel = $("#instrument");
  sel.innerHTML = positions.map(p =>
    `<option value="${esc(p.instrument)}">${esc(p.ticker || p.instrument)} — ${esc(p.name || "")}</option>`
  ).join("");
  buildInstrumentList();
  if (positions.length) {
    selectInstrument(positions[0].instrument);
  } else {
    renderInstrumentButton(null);
    $("#posQty").textContent = "—";
    $("#posAvg").textContent = "—";
    $("#posPrice").textContent = "—";
    $("#calcStatus").textContent = "Нет позиций с количеством больше 0";
    setDash(AFTER_OUTPUTS);
    setDash(NEED_OUTPUTS);
  }
}

function renderPosition() {
  const p = selectedPosition();
  if (!p) return;
  const { qty, avg, price } = positionNums(p);
  $("#posQty").textContent = qtyText(qty) + " шт";
  $("#posAvg").textContent = money(avg) + " ₽";
  $("#posPrice").textContent = money(price) + " ₽";
  $("#calcStatus").textContent = "";
  $("#targetPrice").value = "";
  $("#buyPrice").value = price ? String(price) : "";
  $("#buyQty").value = "";
  $("#buySum").value = "";
  lastBuyInput = "qty";
  updateAfterBuy(true);
  updateToTarget(true);
}

function updateAfterBuy(silent = false) {
  const status = $("#afterStatus");
  const p = selectedPosition();
  if (!p) { setDash(AFTER_OUTPUTS); status.textContent = ""; return; }
  const { qty: qty1, avg: avg1 } = positionNums(p);
  const buyPrice = inputNumber("#buyPrice");
  const qtyInput = inputNumber("#buyQty");
  const sumInput = inputNumber("#buySum");
  let qtyBuy = NaN;
  let sum = NaN;
  if (Number.isFinite(buyPrice)) {
    if (lastBuyInput === "sum" && Number.isFinite(sumInput)) {
      sum = sumInput;
      qtyBuy = sum / buyPrice;
    } else if (Number.isFinite(qtyInput)) {
      qtyBuy = qtyInput;
      sum = qtyBuy * buyPrice;
    } else if (Number.isFinite(sumInput)) {
      sum = sumInput;
      qtyBuy = sum / buyPrice;
    }
  }
  if (!Number.isFinite(buyPrice) || !Number.isFinite(qtyBuy) || qtyBuy <= 0) {
    setDash(AFTER_OUTPUTS);
    status.textContent = silent ? "" : (!Number.isFinite(buyPrice) ? "Укажите цену покупки" : "Укажите количество бумаг или сумму покупки");
    return;
  }
  if (wholeOnly()) {
    qtyBuy = Math.floor(qtyBuy);
    if (qtyBuy <= 0) {
      setDash(AFTER_OUTPUTS);
      status.textContent = "Суммы не хватит даже на 1 бумагу";
      return;
    }
    sum = qtyBuy * buyPrice;
  }
  const newQty = qty1 + qtyBuy;
  const newAvg = (qty1 * avg1 + qtyBuy * buyPrice) / newQty;
  const change = avg1 ? (newAvg - avg1) / avg1 * 100 : 0;
  $("#afterAvg").textContent = money(newAvg) + " ₽";
  $("#afterTotalQty").textContent = qtyText(newQty) + " шт";
  $("#afterSum").textContent = money(sum) + " ₽";
  $("#afterChange").textContent = pctText(change);
  status.textContent = "";
}

function updateToTarget(silent = false) {
  const status = $("#targetStatus");
  const p = selectedPosition();
  if (!p) { setDash(NEED_OUTPUTS); status.textContent = ""; return; }
  const { qty: qty1, avg: avg1, price: price2 } = positionNums(p);
  const target = inputNumber("#targetPrice");
  if (!Number.isFinite(target)) {
    setDash(NEED_OUTPUTS);
    status.textContent = silent ? "" : "Введите желаемую среднюю цену или выберите готовую цель ниже";
    return;
  }
  if (avg1 <= price2) {
    setDash(NEED_OUTPUTS);
    status.textContent = "Средняя цена не выше рыночной — усреднять вниз нечего";
    return;
  }
  if (target >= avg1) {
    setDash(NEED_OUTPUTS);
    status.textContent = "Цель должна быть ниже текущей средней (" + money(avg1) + " ₽), иначе докупка не понизит среднюю.";
    return;
  }
  if (target <= price2) {
    setDash(NEED_OUTPUTS);
    status.textContent = "Цель должна быть выше текущей цены (" + money(price2) + " ₽), иначе докупка не понизит среднюю до неё.";
    return;
  }
  const raw = qty1 * (avg1 - target) / (target - price2);
  const q2 = wholeOnly() ? Math.ceil(raw) : raw;
  if (!Number.isFinite(q2) || q2 <= 0) {
    setDash(NEED_OUTPUTS);
    status.textContent = "Укажите желаемую среднюю цену";
    return;
  }
  const cost = q2 * price2;
  const newQty = qty1 + q2;
  const newAvg = (qty1 * avg1 + q2 * price2) / newQty;
  const change = avg1 ? (newAvg - avg1) / avg1 * 100 : 0;
  $("#needQty").textContent = qtyText(q2) + " шт";
  $("#needSum").textContent = money(cost) + " ₽";
  $("#needTotalQty").textContent = qtyText(newQty) + " шт";
  $("#needAvg").textContent = money(newAvg) + " ₽";
  $("#needChange").textContent = pctText(change);
  status.textContent = "";
}

function applyPreset(frac) {
  const p = selectedPosition();
  if (!p) return;
  const { avg, price } = positionNums(p);
  if (!(avg > price)) {
    setDash(NEED_OUTPUTS);
    $("#targetStatus").textContent = "Средняя цена не выше рыночной — усреднять вниз нечего";
    return;
  }
  $("#targetPrice").value = (avg - frac * (avg - price)).toFixed(2);
  updateToTarget();
}

function syncBuyInputs(changed) {
  const price = inputNumber("#buyPrice");
  if (!Number.isFinite(price)) return;
  if (changed === "qty") {
    let qty = inputNumber("#buyQty");
    if (Number.isFinite(qty)) {
      if (wholeOnly()) qty = Math.floor(qty);
      if (qty > 0) $("#buySum").value = (qty * price).toFixed(2);
    }
  } else if (changed === "sum") {
    const sum = inputNumber("#buySum");
    if (Number.isFinite(sum)) {
      let qty = sum / price;
      if (wholeOnly()) qty = Math.floor(qty);
      $("#buyQty").value = qty > 0 ? qty.toFixed(wholeOnly() ? 0 : 2) : "";
    }
  } else if (changed === "price") {
    if (lastBuyInput === "sum") syncBuyInputs("sum");
    else syncBuyInputs("qty");
  }
}

function openCalculator(which) {
  const after = which === "afterBuy";
  $("#calcChoices").hidden = true;
  $("#calcBackRow").hidden = false;
  $("#calcAfterBuyPanel").hidden = !after;
  $("#calcToTargetPanel").hidden = after;
  if (after) updateAfterBuy(true);
  else updateToTarget(true);
  $("#btnBackToChoices").focus();
}
function backToChoices() {
  $("#calcChoices").hidden = false;
  $("#calcBackRow").hidden = true;
  $("#calcAfterBuyPanel").hidden = true;
  $("#calcToTargetPanel").hidden = true;
  const card = document.querySelector(".calc-choice-card");
  if (card) card.focus({ preventScroll: true });
}

$("#instrument").addEventListener("change", renderPosition);
$("#instrumentButton").addEventListener("click", () => {
  const list = $("#instrumentList");
  setListOpen(list.hidden);
});
$("#instrumentList").addEventListener("keydown", event => {
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  event.preventDefault();
  const options = [...event.currentTarget.querySelectorAll(".instrument-option")];
  const index = options.indexOf(document.activeElement);
  const next = event.key === "ArrowDown" ? options[index + 1] : options[index - 1];
  if (next) next.focus();
});
document.addEventListener("click", event => {
  const picker = $("#instrumentPicker");
  if (picker && !picker.contains(event.target)) setListOpen(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") setListOpen(false);
});
$("#buyPrice").addEventListener("input", () => {
  syncBuyInputs("price");
  updateAfterBuy();
});
$("#buyQty").addEventListener("input", () => {
  lastBuyInput = "qty";
  syncBuyInputs("qty");
  updateAfterBuy();
});
$("#buySum").addEventListener("input", () => {
  lastBuyInput = "sum";
  syncBuyInputs("sum");
  updateAfterBuy();
});
$("#wholeShares").addEventListener("change", () => {
  syncBuyInputs(lastBuyInput);
  updateAfterBuy();
  updateToTarget();
});
$("#targetPrice").addEventListener("input", () => updateToTarget());
document.querySelectorAll(".calc-choice-card").forEach(card => {
  card.addEventListener("click", () => openCalculator(card.dataset.calc));
});
$("#btnBackToChoices").addEventListener("click", backToChoices);
document.querySelectorAll(".preset-btn").forEach(btn => {
  btn.addEventListener("click", () => applyPreset(parseFloat(btn.dataset.frac)));
});

(async () => { await load(); })();
