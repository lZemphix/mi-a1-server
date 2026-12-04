import { chromium } from "playwright";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, "web");
const ORIGIN = "http://snowball.local";
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
};

const now = Math.floor(Date.now() / 1000);
const RUB = (value) => ({ value: String(value), currency: "RUB" });
const history = Array.from({ length: 30 }, (_, i) => [
  now - (29 - i) * 86400,
  1200000 + Math.round(Math.sin(i / 3) * 40000) + i * 1500,
]);

const fixtures = {
  "/api/session": { name: "Алексей", connected: true },
  "/api/portfolio": {
    portfolio: {
      total: RUB(1234567.89),
      expected_yield: 12.34,
      captured: now - 120,
      categories: [
        { label: "Акции", value: RUB(417246.5) },
        { label: "Облигации", value: RUB(90252.8) },
        { label: "Фонды", value: RUB(45098.97) },
        { label: "Валюты", value: RUB(-3898.05) },
      ],
      positions: [
        { ticker: "SBER", name: "Сбербанк", kind: "share", quantity: "100", price: RUB(250), average_price: RUB(200), open_price: RUB(220) },
        { ticker: "GAZP", name: "Газпром", kind: "share", quantity: "50", price: RUB(180.5), average_price: RUB(200), open_price: RUB(220) },
        { ticker: "LKOH", name: "Лукойл", kind: "share", quantity: "30", price: RUB(4200), average_price: RUB(3900) },
        { ticker: "OFZ24", name: "ОФЗ 24", kind: "bond", quantity: "10", price: RUB(980.25), average_price: RUB(1000) },
        { ticker: "FXUS", name: "Фонд США", kind: "etf", quantity: "20", price: RUB(3100), average_price: RUB(2950) },
        { ticker: "USD", name: "Доллар", kind: "currency", quantity: "100", price: RUB(89.5), average_price: RUB(90), open_price: RUB(88) },
      ],
    },
    sync: { state: "ready" },
    account: { id: "acc1" },
    accounts: [{ id: "acc1", name: "Основной" }, { id: "acc2", name: "ИИС" }],
    delta: 15234.1,
    history,
  },
  "/api/operations": {
    items: [
      { kind: "BUY", title: "Покупка", ticker: "SBER", instrument_name: "Сбербанк", occurred: now - 3600, account_name: "Основной", value: RUB(-25000) },
      { kind: "DIVIDEND", title: "Дивиденды", ticker: "GAZP", instrument_name: "Газпром", occurred: now - 7200, account_name: "ИИС", value: RUB(3400) },
      { kind: "COUPON", title: "Купон", ticker: "OFZ24", instrument_name: "ОФЗ 24", occurred: now - 86400, account_name: "Основной", value: RUB(1200) },
    ],
    count: 3, page_size: 20, accounts: [{ id: "acc1", name: "Основной" }, { id: "acc2", name: "ИИС" }],
    account: null, timezone: "Europe/Moscow", state: "ready", oldest: now - 86400 * 40, opened: now - 86400 * 50, through: now,
  },
  "/api/income": {
    totals: [{ currency: "RUB", dividends: 12000, coupons: 3400, fees: -800, taxes: -1500, net: 13100 }],
    months: [{ month: "2026-11", currency: "RUB", dividends: 6000, coupons: 1700, fees: -400, taxes: -750, net: 6550 }],
    upcoming: [{ date: now + 86400 * 5, ticker: "SBER", name: "Сбербанк", kind: "DIVIDEND", payment: RUB(25), record: now + 86400 * 2 }],
    missing_amounts: 0, calendar_pending: false, accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow",
  },
  "/api/performance": {
    from: now - 86400 * 30, to: now, opening: RUB(1100000), closing: RUB(1234567.89), state: "ready",
    profit: 150000, deposits: 50000, withdrawals: -20000, xirr: 0.1834, outside_income: 0,
    accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow",
  },
  "/api/structure": {
    total: RUB(1234567.89),
    categories: [
      { label: "Акции", value: RUB(417246.5), weight: 0.338 },
      { label: "Облигации", value: RUB(90252.8), weight: 0.073 },
      { label: "Фонды", value: RUB(45098.97), weight: 0.0365 },
      { label: "Валюты", value: RUB(-3898.05), weight: -0.003 },
    ],
    top: [
      { ticker: "SBER", name: "Сбербанк", quantity: "100", value: RUB(250000), weight: 0.2 },
      { ticker: "GAZP", name: "Газпром", quantity: "50", value: RUB(180500), weight: 0.146 },
    ],
    unvalued: 1, sources: [{ name: "Основной", value: RUB(1234567.89), captured: now - 120, stale: false }], accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow",
  },
  "/api/market": {
    forex: { source: "ЦБ РФ", date: "2026-12-04T11:30:00+03:00", usd: 82.838, eur: 89.9289 },
    crypto: [
      { symbol: "BTC", pair: "BTC/USDT", price: 53266.26 },
      { symbol: "SOL", pair: "SOL/USDT", price: 68.25 },
      { symbol: "GRAM", pair: "GRAM/USDT", price: 0.872 },
    ],
    updated: now,
  },
  "/api/weather": {
    city: "Москва, Москва, Россия",
    temp: -7, feels: -13, humidity: 93, wind: 12, desc: "Снег", code: 332,
    observation: "05:30 PM", saved_city: null,
    days: [
      { date: "2026-12-03", maxtemp: -5, mintemp: -9, sunrise: "08:42 AM", sunset: "04:02 PM", summary: "Снег", code: 332 },
      { date: "2026-12-04", maxtemp: -6, mintemp: -10, sunrise: "08:43 AM", sunset: "04:01 PM", summary: "Облачно", code: 119 },
      { date: "2026-12-05", maxtemp: -4, mintemp: -8, sunrise: "08:44 AM", sunset: "04:00 PM", summary: "Ясно", code: 113 },
    ],
  },
};

const page = process.argv[2] || "index";
const width = Number(process.argv[3] || 1280);
const height = Number(process.argv[4] || 900);
const target = page === "analytics" ? "/analytics#structure" : page === "login" ? "/login" : page === "settings" ? "/settings" : page === "overview" ? "/overview" : "/";

const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome", args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
const p = await context.newPage();

await p.route(`${ORIGIN}/**`, async (route) => {
  const url = new URL(route.request().url());
  const path = url.pathname;
  if (path.startsWith("/api/")) {
    const data = fixtures[path] ?? {};
    return route.fulfill({ status: 200, contentType: "application/json; charset=utf-8", body: JSON.stringify(data) });
  }
  const file = path === "/" ? "index.html" : path.replace(/^\//, "");
  const resolved = /\.\w+$/.test(file) ? file : file + ".html";
  try {
    const body = await readFile(join(WEB, resolved));
    return route.fulfill({ status: 200, contentType: TYPES[resolved.slice(resolved.lastIndexOf("."))] || "application/octet-stream", body });
  } catch {
    return route.fulfill({ status: 404, body: "not found" });
  }
});

await p.goto(`${ORIGIN}${target}`, { waitUntil: "networkidle" });
await p.waitForTimeout(500);

const report = await p.evaluate(() => {
  const sels = [
    ".shell", ".masthead", ".wordmark", ".tabs", ".page-heading", "h1",
    ".metrics", ".metric", ".metric-value", ".panels", ".history-card",
    ".composition-card", ".composition", ".composition li", ".positions",
    ".positions .panel-header", ".table-scroll", ".record-table", ".positions td",
    ".analytics-content", ".analytics-table", ".analytics-filters", ".card",
    ".overview-top", ".ov-card", ".fx-grid", ".summary-grid", ".crypto-grid",
    ".weather-card", ".modal", ".modal-card", ".forecast",
  ];
  const pick = (el) => {
    const r = el.getBoundingClientRect();
    const c = getComputedStyle(el);
    return {
      sel: el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).join(".") : ""),
      rect: { x: +r.x.toFixed(1), y: +r.y.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1) },
      pad: [c.paddingTop, c.paddingRight, c.paddingBottom, c.paddingLeft].map(parseFloat).map((n) => +n.toFixed(1)),
      mar: [c.marginTop, c.marginRight, c.marginBottom, c.marginLeft].map(parseFloat).map((n) => +n.toFixed(1)),
      font: c.fontSize + " / " + c.fontWeight,
      color: c.color, bg: c.backgroundColor,
      overflowX: el.scrollWidth > el.clientWidth + 1 ? `${el.scrollWidth}>${el.clientWidth}` : null,
      text: (el.textContent || "").trim().slice(0, 40),
    };
  };
  const out = [];
  for (const s of sels) for (const el of document.querySelectorAll(s)) out.push(pick(el));

  // global issues
  const issues = [];
  if (document.documentElement.scrollWidth > window.innerWidth + 1)
    issues.push(`HORIZONTAL PAGE OVERFLOW: doc ${document.documentElement.scrollWidth} > viewport ${window.innerWidth}`);

  // edge-touch inside bordered/background cards
  for (const card of document.querySelectorAll(".card, .metric, .composition-card, .positions")) {
    const cr = card.getBoundingClientRect();
    const cs = getComputedStyle(card);
    const padL = parseFloat(cs.paddingLeft), padR = parseFloat(cs.paddingRight);
    for (const child of card.children) {
      const r = child.getBoundingClientRect();
      if (r.width === 0) continue;
      const dLeft = r.left - cr.left, dRight = cr.right - r.right;
      if (dLeft < 6 || dRight < 6)
        issues.push(`EDGE-TOUCH in ${card.className}: <${child.tagName.toLowerCase()}> L=${dLeft.toFixed(1)} R=${dRight.toFixed(1)} (card pad ${padL}/${padR})`);
    }
  }
  // small tap targets
  for (const el of document.querySelectorAll("a, button, select, input, summary")) {
    if (el.closest(".visually-hidden") || el.classList.contains("visually-hidden")) continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.height < 40 || r.width < 40) issues.push(`SMALL TARGET <${el.tagName.toLowerCase()}> ${r.width.toFixed(0)}x${r.height.toFixed(0)} "${(el.textContent||"").trim().slice(0,20)}"`);
  }
  // text overflow (clipped) on leaf-ish nodes
  for (const el of document.querySelectorAll("h1,h2,h3,p,td,th,span,li")) {
    if (el.closest(".visually-hidden") || el.classList.contains("visually-hidden")) continue;
    const c = getComputedStyle(el);
    if (c.overflow === "hidden" && el.scrollWidth > el.clientWidth + 1)
      issues.push(`CLIPPED TEXT <${el.tagName.toLowerCase()}> "${(el.textContent||"").trim().slice(0,24)}" ${el.scrollWidth}>${el.clientWidth}`);
  }
  return { viewport: { w: window.innerWidth, h: window.innerHeight }, doc: { w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight }, elements: out, issues };
});

console.log(JSON.stringify({ page, ...report }, null, 2));
await browser.close();