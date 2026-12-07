const API = "/api/portfolio";
const $ = s => document.querySelector(s);
let positions = [];

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
function money(v) {
  return Number(v).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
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
  $("#resultSection").hidden = true;
  $("#calcStatus").textContent = "";
  $("#targetPrice").value = "";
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

$("#instrument").addEventListener("change", renderPosition);
$("#targetPrice").addEventListener("input", () => {
  $("#resultSection").hidden = true;
  $("#calcStatus").textContent = "";
});
$("#btnCalc").addEventListener("click", calc);

(async () => { await load(); })();
