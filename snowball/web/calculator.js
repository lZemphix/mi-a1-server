const API = "/api/portfolio";
const $ = s => document.querySelector(s);
let positions = [];
let lastBuyInput = "qty";

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
function money(v) {
  return Number(v).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function inputNumber(selector) {
  const el = $(selector);
  const value = el ? el.value.trim().replace(/\s+/g, "").replace(",", ".") : "";
  const number = parseFloat(value);
  return Number.isFinite(number) && number > 0 ? number : NaN;
}
function clearResult() {
  $("#resultSection").hidden = true;
  $("#calcStatus").textContent = "";
}
function selectedPosition() {
  const sel = $("#instrument");
  return sel && sel.value ? positions.find(x => x.instrument === sel.value) : null;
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
  if (positions.length) {
    sel.dispatchEvent(new Event("change"));
  } else {
    $("#resultSection").hidden = true;
    $("#posQty").textContent = "—";
    $("#posAvg").textContent = "—";
    $("#posPrice").textContent = "—";
    $("#calcStatus").textContent = "Нет позиций с количеством больше 0";
  }
}

function renderPosition() {
  const sel = $("#instrument");
  if (!sel.value) return;
  const p = positions.find(x => x.instrument === sel.value);
  if (!p) return;
  const qty = parseFloat(p.quantity || 0);
  const avg = parseFloat(p.average_price.value || 0);
  const price = parseFloat(p.price.value || 0);
  $("#posQty").textContent = money(qty) + " шт";
  $("#posAvg").textContent = money(avg) + " ₽";
  $("#posPrice").textContent = money(price) + " ₽";
  clearResult();
  $("#targetPrice").value = "";
  $("#buyPrice").value = price ? String(price) : "";
  $("#buyQty").value = "";
  $("#buySum").value = "";
  lastBuyInput = "qty";
}

async function calc() {
  const sel = $("#instrument");
  if (!sel.value) return;
  const p = positions.find(x => x.instrument === sel.value);
  if (!p) return;
  const qty1 = parseFloat(p.quantity || 0);
  const avg1 = parseFloat(p.average_price.value || 0);
  const price2 = parseFloat(p.price.value || 0);
  const target = parseFloat($("#targetPrice").value || 0);
  const status = $("#calcStatus");
  const result = $("#resultSection");
  if (!target || !isFinite(target)) {
    status.textContent = "Введите целевую среднюю цену";
    return;
  }
  const denom = target - price2;
  if (denom <= 0) {
    status.textContent = "Цель должна быть выше текущей цены (" + money(price2) + " ₽), иначе докупка не понизит среднюю.";
    result.hidden = true;
    return;
  }
  if (target >= avg1) {
    status.textContent = "Цель должна быть ниже текущей средней (" + money(avg1) + " ₽), иначе докупка не понизит среднюю.";
    result.hidden = true;
    return;
  }
  const q2 = qty1 * (avg1 - target) / denom;
  const cost = q2 * price2;
  const newQty = qty1 + q2;
  $("#resQty").textContent = money(q2) + " шт";
  $("#resCost").textContent = money(cost) + " ₽";
  $("#resTotalQty").textContent = money(newQty) + " шт";
  $("#resNewAvg").textContent = money(target) + " ₽";
  result.hidden = false;
  status.textContent = "";
}

function calcAfterBuy() {
  const p = selectedPosition();
  if (!p) return;
  const qty1 = parseFloat(p.quantity || 0);
  const avg1 = parseFloat(p.average_price.value || 0);
  const status = $("#calcStatus");
  const result = $("#resultSection");
  const buyPrice = inputNumber("#buyPrice");
  if (!Number.isFinite(buyPrice)) {
    status.textContent = "Укажите цену покупки";
    result.hidden = true;
    return;
  }
  const qtyInput = inputNumber("#buyQty");
  const sumInput = inputNumber("#buySum");
  let qtyBuy;
  let sum;
  if (lastBuyInput === "sum" && Number.isFinite(sumInput)) {
    sum = sumInput;
    qtyBuy = sum / buyPrice;
  } else if (Number.isFinite(qtyInput)) {
    qtyBuy = qtyInput;
    sum = qtyBuy * buyPrice;
  } else if (Number.isFinite(sumInput)) {
    sum = sumInput;
    qtyBuy = sum / buyPrice;
  } else {
    status.textContent = "Укажите количество бумаг или сумму покупки";
    result.hidden = true;
    return;
  }
  if (!Number.isFinite(qtyBuy) || qtyBuy <= 0) {
    status.textContent = "Укажите количество бумаг или сумму покупки";
    result.hidden = true;
    return;
  }
  const newQty = qty1 + qtyBuy;
  const newAvg = (qty1 * avg1 + qtyBuy * buyPrice) / newQty;
  $("#resQty").textContent = money(qtyBuy) + " шт";
  $("#resCost").textContent = money(sum) + " ₽";
  $("#resTotalQty").textContent = money(newQty) + " шт";
  $("#resNewAvg").textContent = money(newAvg) + " ₽";
  result.hidden = false;
  status.textContent = "";
}

function syncBuyInputs(changed) {
  const price = inputNumber("#buyPrice");
  if (!Number.isFinite(price)) return;
  if (changed === "qty") {
    const qty = inputNumber("#buyQty");
    if (Number.isFinite(qty)) $("#buySum").value = (qty * price).toFixed(2);
  } else if (changed === "sum") {
    const sum = inputNumber("#buySum");
    if (Number.isFinite(sum)) $("#buyQty").value = (sum / price).toFixed(2);
  } else if (changed === "price") {
    if (lastBuyInput === "sum") syncBuyInputs("sum");
    else syncBuyInputs("qty");
  }
}

function renderMode() {
  const afterBuy = $("#calcMode").value === "afterBuy";
  $("#modeToTarget").hidden = afterBuy;
  $("#modeAfterBuy").hidden = !afterBuy;
  clearResult();
  if (afterBuy && !$("#buyPrice").value) {
    const p = selectedPosition();
    if (p) $("#buyPrice").value = String(parseFloat(p.price.value || 0) || "");
  }
}

$("#instrument").addEventListener("change", renderPosition);
$("#calcMode").addEventListener("change", renderMode);
$("#targetPrice").addEventListener("input", clearResult);
$("#buyPrice").addEventListener("input", () => {
  clearResult();
  syncBuyInputs("price");
});
$("#buyQty").addEventListener("input", () => {
  lastBuyInput = "qty";
  clearResult();
  syncBuyInputs("qty");
});
$("#buySum").addEventListener("input", () => {
  lastBuyInput = "sum";
  clearResult();
  syncBuyInputs("sum");
});
$("#btnCalc").addEventListener("click", calc);
$("#btnCalcAfterBuy").addEventListener("click", calcAfterBuy);

(async () => { await load(); })();
