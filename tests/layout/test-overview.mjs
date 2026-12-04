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
    portfolio: {
      total: RUB(1234567.89), expected_yield: 12.34, captured: now - 120, categories: [],
      positions: [
        { ticker: "SBER", name: "Сбербанк", kind: "share", quantity: "100", price: RUB(250), average_price: RUB(200), open_price: RUB(220) },
        { ticker: "GAZP", name: "Газпром", kind: "share", quantity: "50", price: RUB(180.5), average_price: RUB(200), open_price: RUB(220) },
      ],
    },
    sync: { state: "ready" }, account: { id: "acc1" }, accounts: [{ id: "acc1", name: "Основной" }], delta: 100, history: [],
  },
  "/api/market": { forex: { source: "ЦБ РФ", date: "2026-12-04T11:30:00+03:00", usd: 82.838, eur: 89.9289 }, crypto: [{ symbol: "BTC", pair: "BTC/USDT", price: 53266.26 }], updated: now },
  "/api/weather": { city: "Москва", temp: -7, feels: -13, humidity: 93, wind: 12, desc: "Снег", code: 332, observation: "05:30 PM", saved_city: null, days: [{ date: "2026-12-03", maxtemp: -5, mintemp: -9, sunrise: "08:42 AM", sunset: "04:02 PM", summary: "Снег", code: 332 }] },
};
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome", args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
const p = await context.newPage();
const errors = [];
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
p.on("pageerror", (e) => errors.push("PAGEERROR: " + e.message));
await p.route(`${ORIGIN}/**`, async (route) => {
  const path = new URL(route.request().url()).pathname;
  if (path.startsWith("/api/")) return route.fulfill({ status: 200, contentType: "application/json; charset=utf-8", body: JSON.stringify(fixtures[path] ?? {}) });
  const file = path === "/" ? "index.html" : path.replace(/^\//, "").replace(/\/?$/, "") || "index.html";
  const resolved = /\.\w+$/.test(file) ? file : file + ".html";
  try { const body = await readFile(join(WEB, resolved)); return route.fulfill({ status: 200, contentType: TYPES[resolved.slice(resolved.lastIndexOf("."))] || "application/octet-stream", body }); }
  catch (e) { console.error("MISS", path, resolved, e.message); return route.fulfill({ status: 404, body: "not found" }); }
});
await p.goto(`${ORIGIN}/overview`, { waitUntil: "networkidle" });
await p.waitForTimeout(400);
const diag = await p.evaluate(() => ({ title: document.title, hasModal: !!document.getElementById("weather-modal"), body: document.body.innerHTML.length, appjs: !!document.querySelector('script[src="/app.js"]') }));
console.log("DIAG", JSON.stringify(diag));
const before = await p.evaluate(() => {
  const m = document.getElementById("weather-modal");
  return { hidden: m.hidden, usd: document.getElementById("usd-rate").textContent, sum: document.getElementById("sum-total").textContent, crypto: document.getElementById("crypto-grid").textContent.trim().slice(0,40) };
});
await p.click("#weather-card");
await p.waitForTimeout(300);
const opened = await p.evaluate(() => {
  const m = document.getElementById("weather-modal");
  const card = m.querySelector(".modal-card").getBoundingClientRect();
  return { hidden: m.hidden, cardW: +card.width.toFixed(1), cardH: +card.height.toFixed(1), forecast: document.getElementById("wm-forecast").textContent.trim().slice(0,40), input: document.getElementById("wm-city-input").value, overflow: document.body.style.overflow };
});
console.log("OPENED", JSON.stringify(opened)); console.log("ERRORS", JSON.stringify(errors));
await p.click(".modal-close");
await p.waitForTimeout(200);
const closed = await p.evaluate(() => document.getElementById("weather-modal").hidden);
console.log(JSON.stringify({ before, opened, closed, errors }, null, 2));
await browser.close();