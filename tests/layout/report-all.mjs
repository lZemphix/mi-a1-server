import { chromium } from "playwright";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, "web");
const ORIGIN = "http://snowball.local";
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8" };
const now = Math.floor(Date.now() / 1000);
const RUB = (v) => ({ value: String(v), currency: "RUB" });
const fixtures = {
  "/api/session": { name: "Алексей", connected: true },
  "/api/portfolio": {
    portfolio: { total: RUB(1234567.89), expected_yield: 12.34, captured: now - 120, categories: [{ label: "Акции", value: RUB(417246.5) }], positions: [
      { ticker: "SBER", name: "Сбербанк", kind: "share", quantity: "100", price: RUB(250), average_price: RUB(200), open_price: RUB(220) },
      { ticker: "GAZP", name: "Газпром", kind: "share", quantity: "50", price: RUB(180.5), average_price: RUB(200), open_price: RUB(220) }] },
    sync: { state: "ready" }, account: { id: "acc1" }, accounts: [{ id: "acc1", name: "Основной" }], delta: 100,
    history: Array.from({ length: 30 }, (_, i) => [now - (29 - i) * 86400, 1200000 + i * 1500]),
  },
  "/api/market": { forex: { source: "ЦБ РФ", date: "2026-12-04T11:30:00+03:00", usd: 82.838, eur: 89.9289 }, crypto: [{ symbol: "BTC", pair: "BTC/USDT", price: 53266.26 }, { symbol: "SOL", pair: "SOL/USDT", price: 68.25 }, { symbol: "GRAM", pair: "GRAM/USDT", price: 0.872 }], updated: now },
  "/api/weather": { city: "Москва, Москва, Россия", temp: -7, feels: -13, humidity: 93, wind: 12, desc: "Снег", observation: "05:30 PM", saved_city: null, days: [{ date: "2026-12-03", maxtemp: -5, mintemp: -9, sunrise: "08:42 AM", sunset: "04:02 PM", summary: "Снег" }, { date: "2026-12-04", maxtemp: -6, mintemp: -10, sunrise: "08:43 AM", sunset: "04:01 PM", summary: "Облачно" }] },
  "/api/operations": { items: [], count: 0, page_size: 20, accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow", state: "ready", oldest: now, opened: now, through: now },
  "/api/income": { totals: [], months: [], upcoming: [], missing_amounts: 0, calendar_pending: false, accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow" },
  "/api/performance": { from: now - 86400 * 30, to: now, opening: RUB(1100000), closing: RUB(1234567.89), state: "ready", profit: 150000, deposits: 50000, withdrawals: -20000, xirr: 0.1834, outside_income: 0, accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow" },
  "/api/structure": { total: RUB(1234567.89), categories: [{ label: "Акции", value: RUB(417246.5), weight: 0.338 }], top: [{ ticker: "SBER", name: "Сбербанк", quantity: "100", value: RUB(250000), weight: 0.2 }], unvalued: 0, sources: [{ name: "Основной", value: RUB(1234567.89), captured: now - 120, stale: false }], accounts: [{ id: "acc1", name: "Основной" }], account: null, timezone: "Europe/Moscow" },
};

const SELS = [".shell", ".masthead", ".tabs", ".page-heading", "h1", ".metrics", ".metric", ".panels", ".card", ".positions", ".overview-top", ".ov-card", ".fx-grid", ".summary-grid", ".crypto-grid", ".weather-card", ".modal", ".modal-card", ".forecast", ".record-table", ".analytics-content"];
const targets = { overview: "/overview", index: "/", settings: "/settings", analytics: "/analytics#structure", login: "/login" };

const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome", args: ["--no-sandbox"] });
const results = [];
for (const [page, w, h] of [["index", 1280, 900], ["index", 390, 844], ["settings", 1280, 900], ["settings", 390, 844]]) {
  const context = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  const p = await context.newPage();
  await p.route(`${ORIGIN}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.startsWith("/api/")) return route.fulfill({ status: 200, contentType: "application/json; charset=utf-8", body: JSON.stringify(fixtures[path] ?? {}) });
    const file = path === "/" ? "index.html" : path.replace(/^\//, "");
    const resolved = /\.\w+$/.test(file) ? file : file + ".html";
    try { const body = await readFile(join(WEB, resolved)); return route.fulfill({ status: 200, contentType: TYPES[resolved.slice(resolved.lastIndexOf("."))] || "application/octet-stream", body }); }
    catch { return route.fulfill({ status: 404, body: "not found" }); }
  });
  await p.goto(`${ORIGIN}${targets[page]}`, { waitUntil: "networkidle" });
  await p.waitForTimeout(400);
  const rep = await p.evaluate((sels) => {
    const issues = [];
    if (document.documentElement.scrollWidth > window.innerWidth + 1) issues.push(`PAGE OVERFLOW ${document.documentElement.scrollWidth}>${window.innerWidth}`);
    for (const card of document.querySelectorAll(".card, .metric, .ov-card, .summary-item, .crypto-item, .positions")) {
      const cr = card.getBoundingClientRect(); const cs = getComputedStyle(card);
      const padL = parseFloat(cs.paddingLeft), padR = parseFloat(cs.paddingRight);
      for (const child of card.children) { const r = child.getBoundingClientRect(); if (!r.width) continue; const dl = r.left - cr.left, dr = cr.right - r.right; if (dl < 6 || dr < 6) issues.push(`EDGE ${card.className}: <${child.tagName.toLowerCase()}> L=${dl.toFixed(1)} R=${dr.toFixed(1)}`); }
    }
    for (const el of document.querySelectorAll("a, button, select, input, summary")) { if (el.closest(".visually-hidden")) continue; const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue; if (r.height < 40 || r.width < 40) issues.push(`SMALL ${el.tagName.toLowerCase()} ${r.width.toFixed(0)}x${r.height.toFixed(0)} "${(el.textContent||"").trim().slice(0,16)}"`); }
    for (const el of document.querySelectorAll("h1,h2,h3,p,td,th,span,li")) { if (el.closest(".visually-hidden")) continue; const c = getComputedStyle(el); if (c.overflow === "hidden" && el.scrollWidth > el.clientWidth + 1) issues.push(`CLIP <${el.tagName.toLowerCase()}> "${(el.textContent||"").trim().slice(0,20)}"`); }
    return { doc: { w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight }, issues };
  }, SELS);
  results.push({ page, w, h, ...rep });
  await context.close();
}
await browser.close();
for (const r of results) { console.log(`=== ${r.page} ${r.w}x${r.h} doc=${r.doc.w}x${r.doc.h}`); console.log(r.issues.length ? r.issues.map((i) => "  - " + i).join("\n") : "  (none)"); }