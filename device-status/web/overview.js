"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 6 });
const money = new Intl.NumberFormat("ru", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("ru", {
  style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const signedMoney = new Intl.NumberFormat("ru", {
  minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const date = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
const dayLabel = new Intl.DateTimeFormat("ru", { weekday: "short", day: "numeric", month: "short" });
const weekday = new Intl.DateTimeFormat("ru", { weekday: "short" });
const LOC_KEY = "snowball.weatherLocation";

let weatherCache = null;

function text(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

function setTrend(node, value) {
  node.dataset.trend = value > 0 ? "positive" : value < 0 ? "negative" : "";
}

const ICONS = {
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A8.5 8.5 0 1 1 11.2 3a6.5 6.5 0 0 0 9.8 9.8z"/></svg>',
  partly: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="3"/><path d="M8 2v1M8 13v1M2 8h1M13 8h1M3.5 3.5l.7.7M11.8 11.8l.7.7"/><path d="M9.5 18h7.5a3 3 0 0 0 .2-6 4.5 4.5 0 0 0-8.6 1.3A2.4 2.4 0 0 0 9.5 18z"/></svg>',
  cloud: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18h10a4 4 0 0 0 .3-8 5.5 5.5 0 0 0-10.5 1.6A3.2 3.2 0 0 0 7 18z"/></svg>',
  fog: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 14h10a4 4 0 0 0 .3-8 5.5 5.5 0 0 0-10.5 1.6A3.2 3.2 0 0 0 7 14z"/><path d="M5 18h14M7 21h10"/></svg>',
  rain: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 15h10a4 4 0 0 0 .3-8 5.5 5.5 0 0 0-10.5 1.6A3.2 3.2 0 0 0 7 15z"/><path d="M8 18l-1 2.5M12 18l-1 2.5M16 18l-1 2.5"/></svg>',
  snow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 14h10a4 4 0 0 0 .3-8 5.5 5.5 0 0 0-10.5 1.6A3.2 3.2 0 0 0 7 14z"/><path d="M9 18v3M7.7 18.8l2.6 1.4M10.3 18.8l-2.6 1.4M15 18v3M13.7 18.8l2.6 1.4M16.3 18.8l-2.6 1.4"/></svg>',
  thunder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 14h10a4 4 0 0 0 .3-8 5.5 5.5 0 0 0-10.5 1.6A3.2 3.2 0 0 0 7 14z"/><path d="M13 14l-3 4h3l-2 3"/></svg>',
};

function weatherIcon(code, desc) {
  const text = (desc || "").toLowerCase();
  if (code != null) {
    if (code >= 95) return ICONS.thunder;
    if (code >= 71 && code <= 77) return ICONS.snow;
    if (code === 85 || code === 86) return ICONS.snow;
    if (code >= 51 && code <= 67) return ICONS.rain;
    if (code >= 80 && code <= 82) return ICONS.rain;
    if (code === 45 || code === 48) return ICONS.fog;
    if (code === 0 || code === 1) return ICONS.sun;
    if (code === 2) return ICONS.partly;
    if (code === 3) return ICONS.cloud;
  }
  if (/гроза|thunder|storm/.test(text)) return ICONS.thunder;
  if (/снег|snow|sleet|град/.test(text)) return ICONS.snow;
  if (/дожд|rain|drizzle|морос|ливень/.test(text)) return ICONS.rain;
  if (/туман|fog|mist|дым|haze/.test(text)) return ICONS.fog;
  if (/ясно|солн|clear|sunny/.test(text)) return ICONS.sun;
  if (/переменн|partly/.test(text)) return ICONS.partly;
  return ICONS.cloud;
}

function updatePortfolio(data) {
  const portfolio = data.portfolio;
  const connection = byId("connection");
  const stale = portfolio && Date.now() - portfolio.captured * 1000 > 30 * 60 * 1000;
  connection.dataset.state = stale ? "error" : portfolio ? "ok" : "waiting";
  connection.textContent = stale ? "Снимок устарел" : portfolio ? "Данные обновляются" : "Ожидаем снимок";
  byId("updated").textContent = portfolio ? `Снимок от ${date.format(portfolio.captured * 1000)}` : "Т‑Инвестиции";

  const totalNode = byId("sum-total");
  totalNode.textContent = portfolio?.total
    ? money.format(Number(portfolio.total.value)) + " " + (portfolio.total.currency || "₽")
    : "—";

  const plNode = byId("sum-pl");
  const pl = portfolioPL(portfolio);
  if (pl) {
    plNode.textContent = `${signedMoney.format(pl.value)} ₽ (${percent.format(pl.ratio)})`;
    setTrend(plNode, pl.value);
  } else {
    plNode.textContent = "—";
    plNode.dataset.trend = "";
  }

  const extremes = portfolioExtremes(portfolio);
  renderExtreme("sum-top", extremes.top);
  renderExtreme("sum-bottom", extremes.bottom);
}

function portfolioPL(portfolio) {
  if (!portfolio || !portfolio.positions) return null;
  let total = 0;
  let base = 0;
  let counted = 0;
  for (const item of portfolio.positions) {
    const current = item.price;
    const open = item.open_price;
    if (!current || !open) continue;
    const quantity = Number(item.quantity) || 0;
    const diff = Number(current.value) - Number(open.value);
    if (!Number.isFinite(diff)) continue;
    total += diff * quantity;
    base += Number(open.value) * quantity;
    counted += 1;
  }
  if (!counted || !base) return null;
  return { value: total, ratio: total / base };
}

function portfolioExtremes(portfolio) {
  const list = (portfolio?.positions || [])
    .map((item) => ({ item, pl: positionPLToday(item) }))
    .filter((entry) => entry.pl && entry.pl.value);
  if (!list.length) return { top: null, bottom: null };
  list.sort((a, b) => b.pl.ratio - a.pl.ratio);
  return { top: list[0], bottom: list[list.length - 1] };
}

function positionPLToday(item) {
  const current = item.price;
  const open = item.open_price;
  if (!current || !open) return null;
  const quantity = Number(item.quantity) || 0;
  const baseValue = Number(open.value);
  if (!baseValue) return null;
  const diff = Number(current.value) - baseValue;
  return { value: diff * quantity, ratio: diff / baseValue };
}

function positionPL(item) {
  const current = item.price;
  const base = item.average_price;
  if (!current || !base) return null;
  const quantity = Number(item.quantity) || 0;
  const baseValue = Number(base.value);
  if (!baseValue) return null;
  const diff = Number(current.value) - baseValue;
  return { value: diff * quantity, ratio: diff / baseValue };
}

function renderExtreme(id, entry) {
  const node = byId(id);
  if (!entry) {
    node.textContent = "—";
    node.dataset.trend = "";
    return;
  }
  const { item, pl } = entry;
  node.replaceChildren(
    text("span", item.name || item.ticker || "—", "extreme-name"),
    text("span", `${signedMoney.format(pl.value)} ₽ (${percent.format(pl.ratio)})`, "extreme-pl mono"),
  );
  setTrend(node, pl.value);
}

async function loadMarket() {
  try {
    const response = await fetch("/api/market", { signal: AbortSignal.timeout(8000) });
    if (!response.ok) throw new Error("market");
    renderMarket(await response.json());
  } catch {
    byId("usd-rate").textContent = "—";
    byId("eur-rate").textContent = "—";
  }
}

function renderMarket(data) {
  const forex = data.forex || {};
  byId("usd-rate").textContent = forex.usd ? money.format(forex.usd) + " ₽" : "—";
  byId("eur-rate").textContent = forex.eur ? money.format(forex.eur) + " ₽" : "—";

  const grid = byId("crypto-grid");
  const items = data.crypto || [];
  grid.replaceChildren(...items.map((coin) => {
    const card = document.createElement("div");
    card.className = "crypto-item";
    card.append(
      text("span", coin.pair, "crypto-pair"),
      text("span", coin.price ? money.format(coin.price) + " $" : "—", "crypto-price mono"),
    );
    return card;
  }));
}

function formatFxDate(value) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : date.format(parsed);
}

const COOKIE_KEY = "sw_loc";

function readCookie() {
  const match = document.cookie.split("; ").find((row) => row.startsWith(COOKIE_KEY + "="));
  if (!match) return null;
  try {
    return JSON.parse(decodeURIComponent(match.slice(COOKIE_KEY.length + 1)));
  } catch {
    return null;
  }
}

function writeCookie(value) {
  try {
    document.cookie = COOKIE_KEY + "=" + encodeURIComponent(JSON.stringify(value))
      + "; max-age=31536000; path=/; SameSite=Lax";
  } catch {
    /* ignore */
  }
}

function readSavedLocation() {
  try {
    const raw = localStorage.getItem(LOC_KEY);
    if (raw) {
      const data = JSON.parse(raw);
      if (data && typeof data === "object") return data;
    }
  } catch {
    /* localStorage may be blocked */
  }
  return readCookie();
}

function locationQuery(loc) {
  if (loc && loc.lat != null && loc.lon != null) {
    const params = new URLSearchParams({ lat: loc.lat, lon: loc.lon });
    if (loc.label) params.set("label", loc.label);
    return `?${params}`;
  }
  return "";
}

async function loadWeather() {
  const saved = readSavedLocation();
  try {
    const response = await fetch(`/api/weather${locationQuery(saved)}`, { signal: AbortSignal.timeout(12000) });
    if (!response.ok) throw new Error("weather");
    weatherCache = await response.json();
    renderWeatherCard(weatherCache);
  } catch {
    byId("weather-city").textContent = "Погода недоступна";
    byId("weather-temp").textContent = "";
    byId("weather-desc").textContent = "";
    const icon = byId("weather-icon");
    if (icon) icon.innerHTML = "";
  }
}

function renderWeatherCard(data) {
  byId("weather-city").textContent = data.city || "Погода";
  byId("weather-temp").textContent = data.temp != null ? `${Math.round(data.temp)}°` : "";
  byId("weather-desc").textContent = data.desc || "";
  const icon = byId("weather-icon");
  if (icon) icon.innerHTML = data.temp != null ? weatherIcon(data.code, data.desc) : "";
  renderForecastStrip(data.days || []);
}

function renderForecastStrip(days) {
  const host = byId("forecast-strip");
  if (!host) return;
  if (!days.length) {
    host.replaceChildren(text("p", "—", "empty"));
    return;
  }
  host.replaceChildren(...days.slice(0, 7).map((day) => {
    const chip = document.createElement("div");
    chip.className = "forecast-chip";
    const title = day.date ? weekday.format(new Date(day.date + "T12:00:00")) : "—";
    chip.append(text("span", title, "fc-date"));
    const icon = text("span", "", "fc-icon");
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = weatherIcon(day.code, day.summary);
    chip.append(icon);
    chip.append(text("span", `${Math.round(day.maxtemp)}°/${Math.round(day.mintemp)}°`, "fc-temp mono"));
    return chip;
  }));
}

let map = null;
let marker = null;
let pendingLocation = null;

function pinIcon() {
  return L.divIcon({ className: "pick-pin", html: '<span class="pick-dot"></span>', iconSize: [18, 18], iconAnchor: [9, 9] });
}

function setPending(lat, lon, label) {
  pendingLocation = { lat, lon, label: label || "" };
  if (marker) marker.setLatLng([lat, lon]);
  const status = byId("wm-status");
  if (status) status.textContent = "Точка выбрана.";
}

function initMap(center, loc) {
  const node = byId("weather-map");
  if (!node) return;
  if (!map) {
    map = L.map(node, { attributionControl: true }).setView(center, 9);
    L.tileLayer("/api/tiles/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: "© OpenStreetMap",
    }).addTo(map);
    map.on("click", (event) => setPending(event.latlng.lat, event.latlng.lng));
  } else {
    map.setView(center, map.getZoom());
  }
  if (marker) marker.setLatLng(center);
  else marker = L.marker(center, { icon: pinIcon() }).addTo(map);
  pendingLocation = loc && loc.lat != null ? { lat: loc.lat, lon: loc.lon, label: loc.label || "" } : null;
  setTimeout(() => map.invalidateSize(), 60);
}

function openWeather() {
  const modal = byId("weather-modal");
  const data = weatherCache;
  byId("wm-city").textContent = data?.city || "";
  byId("wm-obs").textContent = data?.observation ? `Наблюдение ${data.observation}` : "";
  byId("wm-status").textContent = "";
  const saved = readSavedLocation();
  const center = saved && saved.lat != null ? [saved.lat, saved.lon] : [55.75, 37.62];
  const input = byId("geo-input");
  if (input) input.value = (saved && saved.label) || "";
  hideGeoList();
  modal.hidden = false;
  document.body.style.overflow = "hidden";
  initMap(center, saved);
  if (input) input.focus();
}

function closeWeather() {
  byId("weather-modal").hidden = true;
  document.body.style.overflow = "";
}


async function saveWeather(event) {
  event.preventDefault();
  const status = byId("wm-status");
  if (!pendingLocation || pendingLocation.lat == null || pendingLocation.lon == null) {
    status.textContent = "Выбери точку на карте.";
    return;
  }
  status.textContent = "Сохраняем…";
  const { lat, lon } = pendingLocation;
  let label = pendingLocation.label || "";
  if (!label) {
    try {
      const response = await fetch(`/api/reverse?lat=${lat}&lon=${lon}`, { signal: AbortSignal.timeout(6000) });
      if (response.ok) label = (await response.json()).label || "";
    } catch {
      label = "";
    }
  }
  const location = { lat, lon, label };
  let stored = false;
  try {
    localStorage.setItem(LOC_KEY, JSON.stringify(location));
    stored = true;
  } catch {
    /* fall through to cookie */
  }
  writeCookie(location);
  if (!stored) {
    status.textContent = "Сохраняем в cookie…";
  }
  await loadWeather();
  if (weatherCache) {
    byId("wm-city").textContent = weatherCache.city || label;
    byId("wm-obs").textContent = weatherCache.observation ? `Наблюдение ${weatherCache.observation}` : "";
    if (pendingLocation) pendingLocation.label = label;
    if (marker && weatherCache) marker.setLatLng([lat, lon]);
  }
  status.textContent = "Сохранено.";
}

function showPortfolioAuth() {
  const connection = byId("connection");
  connection.dataset.state = "error";
  connection.textContent = "Нужен вход";
  const summary = document.querySelector(".ov-summary");
  if (summary) summary.hidden = true;
  const auth = byId("portfolio-auth");
  if (auth) auth.hidden = false;
}

async function loadPortfolio() {
  try {
    const response = await fetch("/api/portfolio", { signal: AbortSignal.timeout(6000) });
    if (response.status === 401) {
      showPortfolioAuth();
      return;
    }
    if (!response.ok) throw new Error("portfolio");
    const auth = byId("portfolio-auth");
    if (auth) auth.hidden = true;
    const summary = document.querySelector(".ov-summary");
    if (summary) summary.hidden = false;
    updatePortfolio(await response.json());
  } catch {
    const connection = byId("connection");
    connection.dataset.state = "error";
    connection.textContent = "Нет связи с дашбордом";
  }
}

let geoTimer = 0;
let geoResults = [];

function hideGeoList() {
  const list = byId("geo-list");
  if (list) list.hidden = true;
}

function renderGeoList(items) {
  const list = byId("geo-list");
  if (!list) return;
  geoResults = items;
  if (!items.length) {
    list.hidden = true;
    return;
  }
  list.replaceChildren(...items.map((item) => {
    const li = document.createElement("li");
    li.className = "geo-item";
    li.textContent = item.label;
    li.addEventListener("click", () => {
      setPending(item.lat, item.lon, item.label);
      if (map) map.setView([item.lat, item.lon], 12);
      if (marker) marker.setLatLng([item.lat, item.lon]);
      const input = byId("geo-input");
      if (input) input.value = item.name || item.label;
      hideGeoList();
    });
    return li;
  }));
  list.hidden = false;
}

async function runGeoSearch(query) {
  if (!query) {
    hideGeoList();
    return;
  }
  try {
    const response = await fetch(`/api/geocode?q=${encodeURIComponent(query)}`, { signal: AbortSignal.timeout(6000) });
    if (!response.ok) throw new Error("geocode");
    renderGeoList(await response.json());
  } catch {
    hideGeoList();
  }
}

function onGeoInput(event) {
  const query = event.target.value.trim();
  clearTimeout(geoTimer);
  geoTimer = setTimeout(() => runGeoSearch(query), 300);
}

function onGeoKey(event) {
  if (event.key === "Enter" && geoResults.length) {
    event.preventDefault();
    const item = geoResults[0];
    setPending(item.lat, item.lon, item.label);
    if (map) map.setView([item.lat, item.lon], 12);
    if (marker) marker.setLatLng([item.lat, item.lon]);
    const input = byId("geo-input");
    if (input) input.value = item.name || item.label;
    hideGeoList();
  }
}

const OR_KEY = "snowball.openrouterKey";
const orForm = byId("or-form");
const orBody = byId("or-body");
const orKeyInput = byId("or-key");
const orStatus = byId("or-status");
const orKeyBtn = byId("or-key-btn");

function orReadKey() {
  try {
    return (localStorage.getItem(OR_KEY) || "").trim();
  } catch {
    return "";
  }
}

function orRender(data) {
  if (!data || data.limit == null) {
    orBody.replaceChildren(text("p", "Не удалось получить лимиты OpenRouter.", "empty"));
    return;
  }
  const parts = [];
  if (data.is_free_tier) {
    parts.push(`Лимит: ${number.format(data.limit)} запросов/день`);
    parts.push(`Использовано: ${number.format(data.usage || 0)}`);
    if (data.limit_remaining != null) parts.push(`Осталось: ${number.format(data.limit_remaining)}`);
  } else {
    parts.push(`Использовано: $${money.format(data.usage || 0)} из $${money.format(data.limit)}`);
    if (data.limit_remaining != null) parts.push(`Осталось: $${money.format(data.limit_remaining)}`);
  }
  const summary = text("p", parts.join(" · "), "or-summary");
  orBody.replaceChildren(summary);
  if (data.limit > 0 && data.usage != null) {
    const bar = text("div", "", "or-bar");
    const fill = text("div", "", "or-fill");
    fill.style.width = `${Math.max(0, Math.min(100, (data.usage / data.limit) * 100))}%`;
    bar.append(fill);
    orBody.append(bar);
  }
  if (data.rate_limit && data.rate_limit.requests) {
    orBody.append(text("p", `Частота: ${data.rate_limit.requests} запросов / ${data.rate_limit.interval}`, "or-note"));
  }
}

async function loadOpenRouter() {
  const key = orReadKey();
  if (!key) {
    orBody.replaceChildren(text("p", "Укажи API-ключ OpenRouter.", "empty"));
    return;
  }
  try {
    const response = await fetch("/api/openrouter", {
      headers: { Authorization: `Bearer ${key}` },
      signal: AbortSignal.timeout(9000),
    });
    if (!response.ok) throw new Error("openrouter");
    orRender(await response.json());
  } catch {
    orBody.replaceChildren(text("p", "Не удалось получить лимиты OpenRouter.", "empty"));
  }
}

if (orKeyBtn) {
  orKeyBtn.addEventListener("click", () => {
    if (orForm) {
      orForm.hidden = !orForm.hidden;
      if (!orForm.hidden && orKeyInput) {
        orKeyInput.value = orReadKey();
        orKeyInput.focus();
      }
    }
  });
}

if (orForm) {
  orForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const key = (orKeyInput.value || "").trim();
    if (!key) {
      orStatus.textContent = "Вставь ключ.";
      return;
    }
    try {
      localStorage.setItem(OR_KEY, key);
    } catch {
      orStatus.textContent = "Не удалось сохранить.";
      return;
    }
    orStatus.textContent = "Сохранено.";
    orForm.hidden = true;
    await loadOpenRouter();
  });
}

byId("weather-card").addEventListener("click", openWeather);
byId("weather-form").addEventListener("submit", saveWeather);
const geoInput = byId("geo-input");
if (geoInput) {
  geoInput.addEventListener("input", onGeoInput);
  geoInput.addEventListener("keydown", onGeoKey);
}
document.addEventListener("click", (event) => {
  if (!event.target.closest(".geo-search")) hideGeoList();
});
document.querySelectorAll("[data-close]").forEach((el) => el.addEventListener("click", closeWeather));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !byId("weather-modal").hidden) closeWeather();
});

loadPortfolio();
loadMarket();
loadWeather();
loadOpenRouter();
setInterval(loadMarket, 5 * 60_000);
setInterval(loadWeather, 10 * 60_000);
setInterval(loadPortfolio, 60_000);
setInterval(loadOpenRouter, 5 * 60_000);