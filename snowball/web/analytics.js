"use strict";

const tabs = {
  operations: "Операции",
  income: "Доход",
  performance: "Доходность",
  structure: "Структура",
};
const kinds = {
  BUY: "Покупка", BUY_CARD: "Покупка с карты", BUY_MARGIN: "Покупка с плечом",
  SELL: "Продажа", SELL_CARD: "Продажа с выводом", SELL_MARGIN: "Продажа с плечом",
  INPUT: "Пополнение", INPUT_SWIFT: "Пополнение", INPUT_ACQUIRING: "Пополнение",
  INP_MULTI: "Перевод на счёт", OUTPUT: "Вывод", OUTPUT_SWIFT: "Вывод",
  OUTPUT_ACQUIRING: "Вывод", OUT_MULTI: "Перевод со счёта",
  INPUT_SECURITIES: "Ввод бумаг", OUTPUT_SECURITIES: "Вывод бумаг",
  TRANS_IIS_BS: "Перевод бумаг", TRANS_BS_BS: "Перевод бумаг",
  DIVIDEND: "Дивиденды", DIV_EXT: "Дивиденды вне счёта", DIVIDEND_TRANSFER: "Перевод дивидендов",
  COUPON: "Купон", BOND_REPAYMENT: "Погашение облигации", BOND_REPAYMENT_FULL: "Погашение облигации",
  ACCRUING_VARMARGIN: "Начисление вариационной маржи", WRITING_OFF_VARMARGIN: "Списание вариационной маржи",
};
const returnStates = {
  no_account: "Подключи токен Т‑Инвестиций в разделе «Портфель».",
  operations_pending: "Ждём историю операций для расчёта доходности.",
  snapshots_pending: "За выбранный период пока нет двух снимков с полной историей операций между ними.",
  security_transfer: "За этот период был перевод ценных бумаг. Для расчёта нужна их стоимость на дату перевода.",
  unsupported_cash_flow: "Есть внешний денежный поток, который не удалось учесть в рублях.",
};
const byId = (id) => document.getElementById(id);
const content = byId("analytics-content");
const status = byId("analytics-status");
const account = byId("analytics-account");
const period = byId("analytics-period");
let date;
let day;
let timezone;
const month = new Intl.DateTimeFormat("ru", { month: "long", year: "numeric", timeZone: "UTC" });
const percent = new Intl.NumberFormat("ru", { style: "percent", maximumFractionDigits: 2 });
const number = new Intl.NumberFormat("ru");
const formats = new Map();
let view;
let page = 1;
let request;

function element(tag, label, className) {
  const node = document.createElement(tag);
  if (label !== undefined) node.textContent = label;
  if (className) node.className = className;
  return node;
}

function amount(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  const code = currency === "RUR" ? "RUB" : currency;
  if (!/^[A-Z]{3}$/.test(code)) return number.format(Number(value));
  if (!formats.has(code)) {
    formats.set(code, new Intl.NumberFormat("ru", { style: "currency", currency: code }));
  }
  return formats.get(code).format(Number(value));
}

function category(kind, fallback) {
  if (kinds[kind]) return kinds[kind];
  if (kind.endsWith("_FEE") || kind === "TRACK_MFEE" || kind === "TRACK_PFEE") return "Комиссия";
  if (kind.startsWith("TAX") || kind.includes("_TAX") || kind === "OUT_STAMP_DUTY") return "Налог";
  return fallback || kind;
}

function table(title, headings, rows, { layout = "details", empty = "За выбранный период данных пока нет." } = {}) {
  const section = element("section", undefined, "card analytics-table");
  if (title) section.append(element("h2", title, "panel-header"));
  if (!rows.length) {
    section.append(element("p", empty, "empty"));
    return section;
  }
  const scroll = element("div", undefined, "table-scroll");
  const grid = element("table", undefined, "record-table record-table--" + layout);
  grid.setAttribute("role", "table");
  if (title) grid.setAttribute("aria-label", title);
  const headers = element("tr");
  headers.setAttribute("role", "row");
  for (const label of headings) {
    const heading = element("th", label);
    heading.scope = "col";
    heading.setAttribute("role", "columnheader");
    headers.append(heading);
  }
  const thead = grid.createTHead();
  thead.setAttribute("role", "rowgroup");
  thead.append(headers);
  const tbody = grid.createTBody();
  tbody.setAttribute("role", "rowgroup");
  for (const row of rows) {
    const tr = tbody.insertRow();
    tr.setAttribute("role", "row");
    for (const [index, cell] of row.entries()) {
      const td = tr.insertCell();
      td.setAttribute("role", "cell");
      const label = element("small", headings[index], "record-label");
      label.setAttribute("aria-hidden", "true");
      const value = element("div", undefined, "record-value");
      if (cell instanceof Node) value.append(cell);
      else value.textContent = cell ?? "—";
      td.append(label, value);
    }
  }
  scroll.append(grid);
  section.append(scroll);
  return section;
}

function metric(label, value) {
  const card = element("section", undefined, "metric card");
  card.append(element("h2", label), element("p", value, "metric-value"));
  return card;
}

function button(label, next, disabled) {
  const node = element("button", label, "secondary");
  node.type = "button";
  node.disabled = disabled;
  node.addEventListener("click", async () => {
    page = next;
    if (await load()) {
      const heading = byId("analytics-title");
      heading.focus({ preventScroll: true });
      heading.scrollIntoView({ block: "start" });
    }
  });
  return node;
}

function renderOperations(data) {
  content.append(table("История операций", ["Дата", "Операция", "Счёт", "Сумма"], data.items.map((item) => {
    const label = category(item.kind, item.title);
    const detail = element("span", label);
    const instrument = [item.ticker, item.instrument_name].filter(Boolean).join(" · ");
    if (instrument) detail.append(element("small", instrument, "cell-detail"));
    if (item.title && item.title !== label) {
      detail.append(element("small", item.title, "cell-detail"));
    }
    return [date.format(item.occurred * 1000), detail, item.account_name, amount(item.value, item.currency)];
  }), { layout: "operations" }));
  const pages = Math.ceil(data.count / data.page_size);
  if (pages > 1 || page > 1) {
    const nav = element("nav", undefined, "analytics-pagination");
    nav.setAttribute("aria-label", "Страницы операций");
    nav.append(button("Назад", page - 1, page <= 1), element("span", page + " / " + Math.max(1, pages)),
      button("Дальше", page + 1, page >= pages));
    content.append(nav);
  }
}

function renderIncome(data) {
  const columns = ["Дивиденды", "Купоны", "Комиссии", "Налоги", "Итого"];
  const amounts = (row) => ["dividends", "coupons", "fees", "taxes", "net"].map((key) => amount(row[key], row.currency));

  const rub = data.totals.find((row) => row.currency === "RUB") || data.totals[0];
  if (rub) {
    const metrics = element("div", undefined, "metrics");
    metrics.append(
      metric("Дивиденды (12 мес)", amount(rub.dividends, rub.currency)),
      metric("Купоны (12 мес)", amount(rub.coupons, rub.currency)),
      metric("Налоги", amount(rub.taxes, rub.currency)),
      metric("Комиссии", amount(rub.fees, rub.currency)),
      metric("Чистый доход", amount(rub.net, rub.currency)),
    );
    content.append(metrics);
  }

  if (data.forecast_months && data.forecast_months.length) {
    content.append(table("Прогноз выплат по месяцам", ["Месяц", "Валюта", "Сумма", "Выплат"],
      data.forecast_months.map((row) => [
        month.format(new Date(row.month + "-01T00:00:00Z")), row.currency,
        amount(row.total, row.currency), number.format(row.count),
      ]), { layout: "income", empty: "Прогноз пока не сформирован." }));
  }

  if (data.by_issuer && data.by_issuer.length) {
    content.append(table("По эмитентам (12 мес)", ["Инструмент", "Валюта", "Доход", "Выплат"],
      data.by_issuer.map((row) => [
        [row.ticker, row.name].filter(Boolean).join(" · ") || row.instrument,
        row.currency, amount(row.value, row.currency), number.format(row.count),
      ]), { layout: "income", empty: "За 12 мес выплат не было." }));
  }

  content.append(table("История по месяцам", ["Месяц", "Валюта", ...columns], data.months.map((row) => [
    month.format(new Date(row.month + "-01T00:00:00Z")), row.currency, ...amounts(row),
  ]), { layout: "monthly" }));

  if (data.missing_amounts) {
    content.append(element("p", "Операций без суммы или валюты: " + data.missing_amounts + ".", "muted"));
  }

  content.append(table("Объявленные выплаты на 90 дней", ["Дата выплаты", "Инструмент", "Тип", "Кол-во", "Сумма", "Дата реестра"],
    data.upcoming.map((item) => [
      day.format(item.date * 1000), [item.ticker, item.name].filter(Boolean).join(" · ") || item.instrument,
      category(item.kind), number.format(Number(item.quantity) || 0),
      item.total ? amount(item.total, item.payment.currency) : "—",
      item.record ? day.format(item.record * 1000) : "—",
    ]), { layout: "payouts", empty: "По текущим позициям пока нет опубликованных дат выплат." }));

  const note = data.calendar_pending ? "Календарь ещё загружается для части бумаг. " : "";
  content.append(element("p", note + "Календарь показывает суммы на бумагу. Право на выплату зависит от позиции на дату реестра.", "muted"));
}

function renderPerformance(data) {
  if (data.from) {
    content.append(element("p", "По снимкам " + date.format(data.from * 1000) + " — " + date.format(data.to * 1000) + ".", "muted"));
    content.append(table("Стоимость портфеля", ["На начало", "На конец"], [[amount(data.opening), amount(data.closing)]],
      { layout: "comparison" }));
  }
  if (data.state !== "ready") {
    content.append(element("p", returnStates[data.state], "notice card"));
    return;
  }
  const metrics = element("div", undefined, "metrics");
  metrics.append(
    metric("Результат с учётом потоков", amount(data.profit)),
    metric("Пополнения", amount(data.deposits)),
    metric("Выводы", amount(data.withdrawals)),
    metric("XIRR, годовых", data.xirr === null ? "—" : percent.format(data.xirr)),
  );
  if (Number(data.outside_income)) metrics.append(metric("Выплаты вне счёта", amount(data.outside_income)));
  content.append(metrics);
  if (data.xirr === null) {
    content.append(element("p", "Для этих дат и денежных потоков годовую ставку не удалось однозначно рассчитать.", "muted"));
  }
}

function renderStructure(data) {
  if (data.total !== null) content.append(metric("Стоимость по выбранным счетам", amount(data.total)));
  const weight = (row) => row.weight === null ? "—" : percent.format(row.weight);
  content.append(table("По классам активов", ["Класс", "Стоимость", "Доля портфеля"],
    data.categories.map((item) => [item.label, amount(item.value), weight(item)]),
    { empty: "Пока нет снимков со стоимостью по классам." }));
  content.append(table("Крупнейшие позиции с рублёвой оценкой", ["Инструмент", "Количество", "Стоимость", "Доля портфеля"],
    data.top.map((item) => [
      [item.ticker, item.name].filter(Boolean).join(" · ") || item.instrument,
      number.format(Number(item.quantity)), amount(item.value), weight(item),
    ]), { layout: "ranking", empty: "Пока нет позиций с доступной оценкой." }));
  if (data.unvalued) {
    content.append(element("p", "Для части позиций (" + data.unvalued + ") не хватает данных для рублёвой оценки.", "muted"));
  }
  content.append(table("Снимки по счетам", ["Счёт", "Стоимость", "Снимок"],
    data.sources.map((item) => [
      item.name, amount(item.value), item.captured ? date.format(item.captured * 1000) + (item.stale ? " · устарел" : "") : "Нет снимка",
    ]), { empty: "Подключи токен Т‑Инвестиций в разделе «Портфель»." }));
}

function showAccounts(data) {
  account.replaceChildren();
  const options = view === "performance" ? [] : [new Option("Все счета", "")];
  for (const item of data.accounts) options.push(new Option(item.name, item.id));
  account.append(...options);
  account.value = data.account ?? "";
  byId("analytics-account-label").hidden = !data.accounts.length;
  if (view === "structure" || !data.accounts.length) return "";
  const sources = data.accounts.filter((item) => data.account === null || item.id === data.account);
  if (sources.some((item) => item.state && item.state !== "ready")) {
    return "Последнее обновление операций не завершилось. Ранее загруженные записи доступны.";
  }
  if (sources.every((item) => item.oldest === null)) return "Загружаем операции из Т‑Инвестиций…";
  if (sources.some((item) => item.oldest === null || item.oldest > item.opened)) {
    return "Архив операций ещё загружается. Пока показаны доступные данные.";
  }
  const through = Math.min(...sources.map((item) => item.through));
  return through ? "Операции загружены по " + date.format(through * 1000) + "." : "";
}

function showDates(nextTimezone) {
  if (timezone === nextTimezone) return;
  timezone = nextTimezone;
  date = new Intl.DateTimeFormat("ru", { dateStyle: "medium", timeStyle: "short", timeZone: timezone });
  day = new Intl.DateTimeFormat("ru", { dateStyle: "medium", timeZone: timezone });
}

const renderers = { operations: renderOperations, income: renderIncome, performance: renderPerformance, structure: renderStructure };

async function load() {
  if (request) request.abort();
  const current = new AbortController();
  request = current;
  const selected = view;
  const params = new URLSearchParams({ days: period.value, page });
  if (account.value) params.set("account", account.value);
  try {
    const response = await fetch("/api/" + selected + "?" + params, { signal: current.signal });
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) throw new Error("Request failed");
    const data = await response.json();
    if (current.signal.aborted) return;
    showDates(data.timezone);
    status.textContent = showAccounts(data);
    content.replaceChildren();
    renderers[selected](data);
    return true;
  } catch (error) {
    if (error.name !== "AbortError") status.textContent = "Не удалось загрузить данные. Попробуй обновить страницу.";
  }
}

function openView() {
  const requested = window.location.hash.slice(1);
  view = Object.hasOwn(tabs, requested) ? requested : "operations";
  page = 1;
  document.title = tabs[view] + " · Snowball";
  byId("analytics-title").textContent = tabs[view];
  byId("analytics-period-label").hidden = view === "structure";
  byId("full-period").textContent = view === "performance" ? "С первого снимка" : "Вся история";
  for (const link of document.querySelectorAll(".portfolio-tabs a")) {
    if (link.hash === "#" + view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  content.replaceChildren();
  status.textContent = "Загружаем данные…";
  load();
}

window.addEventListener("hashchange", openView);
for (const filter of [account, period]) {
  filter.addEventListener("change", () => {
    page = 1;
    load();
  });
}
openView();
setInterval(load, 60_000);
