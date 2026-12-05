"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 1 });
const time = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
const refreshButton = byId("refresh");
const batteryStatuses = {
  Charging: "заряжается",
  Discharging: "разряжается",
  Full: "полный заряд",
  "Not charging": "не заряжается",
};

function bytes(value) {
  const units = ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ"];
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${number.format(value)} ${units[unit]}`;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function usage(used, capacity) {
  return capacity > 0 ? 100 * used / capacity : null;
}

function percent(value) {
  return Number.isFinite(value) ? `${number.format(value)}%` : "—";
}

function formatUptime(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days} дн ${hours} ч`;
  if (hours > 0) return `${hours} ч ${minutes} мин`;
  return `${minutes} мин`;
}

function formatUptimeShort(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${days}:${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
}

function renderMetric(key, value, note, progress) {
  byId(`${key}-value`).textContent = value;
  byId(`${key}-note`).textContent = note;
  const gauge = byId(`${key}-progress`);
  gauge.hidden = !Number.isFinite(progress);
  if (!gauge.hidden) gauge.value = progress;
}

function renderMetrics({ memory, swap, cpu, battery }) {
  renderMetric("memory", bytes(memory.used), `из ${bytes(memory.total)}`, usage(memory.used, memory.total));
  renderMetric("cpu", percent(cpu?.percent), Number.isFinite(cpu?.percent) ? "Среднее за 1 с" : "Нет данных", cpu?.percent);
  const swapNote = swap.total ? `Свободно ${bytes(swap.free)}` : "Отключён";
  renderMetric("swap", bytes(swap.used), swapNote, usage(swap.used, swap.total));
  const temperature = battery?.temperature_c;
  const degrees = Number.isFinite(temperature) ? `${number.format(temperature)} °C` : "Температура —";
  const batteryNote = [degrees, batteryStatuses[battery?.status]].filter(Boolean).join(" · ");
  renderMetric("battery", percent(battery?.percent), battery ? batteryNote : "Нет данных", battery?.percent);
}

function drawSpark(id, values) {
  const svg = byId(id);
  if (!svg) return;
  const nums = values.filter(Number.isFinite);
  if (nums.length < 2) {
    svg.replaceChildren();
    return;
  }
  const low = Math.min(...nums);
  const high = Math.max(...nums);
  const span = high - low || 1;
  const step = 100 / (nums.length - 1);
  const points = nums
    .map((value, index) => `${(index * step).toFixed(2)},${(28 - (value - low) / span * 26).toFixed(2)}`)
    .join(" ");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("points", points);
  svg.replaceChildren(line);
}

function drawSparks(history) {
  const points = history || [];
  drawSpark("memory-spark", points.map((item) => item.mem));
  drawSpark("cpu-spark", points.map((item) => item.cpu));
  drawSpark("swap-spark", points.map((item) => item.swap));
  drawSpark("battery-spark", points.map((item) => item.bat));
}

function connection(state, message) {
  const label = byId("connection");
  if (label.dataset.state !== state) label.dataset.state = state;
  if (label.textContent !== message) label.textContent = message;
}

function renderDisk(disk) {
  const item = element("li", "");
  const heading = element("div", "", "row-heading");
  const name = element("div", "");
  name.append(element("h3", disk.label));
  heading.append(name);
  item.append(heading);
  if (disk.error) {
    item.append(element("p", disk.error, "row-meta"));
    return item;
  }

  const usable = disk.used + disk.available;
  const used = usage(disk.used, usable) ?? 0;
  const share = used > 0 && used < 0.1 ? "<0,1%" : percent(used);
  name.append(element("p", `${disk.source} · ${disk.path}`, "row-meta mono"));
  const available = element("div", bytes(disk.available), "disk-available");
  available.append(element("small", "доступно"));
  heading.append(available);
  const bar = element("progress", "", "disk-progress");
  bar.max = 100;
  bar.setAttribute("aria-label", `Занято на разделе «${disk.label}»`);
  bar.value = used;
  item.append(bar);
  const totals = element("div", "", "disk-totals");
  totals.append(
    element("span", `Занято ${bytes(disk.used)} · ${share}`),
    element("span", `Всего ${bytes(disk.total)}`),
  );
  item.append(totals);
  return item;
}

function renderContainer(container) {
  const item = element("li", "", "container");
  const heading = element("div", "", "row-heading");
  const name = element("div", "");
  name.append(element("h3", container.name, "mono"), element("p", container.image, "row-meta mono"));
  const memory = element("div", container.memory ?? "—", "container-memory");
  memory.append(element("small", "ОЗУ"));
  heading.append(name, memory);
  item.append(heading, element("p", container.status, "container-status"));
  return item;
}

function render(data) {
  const { docker } = data;
  byId("hostname").textContent = data.hostname;
  const uptimeLong = byId("uptime-long");
  if (uptimeLong) uptimeLong.textContent = formatUptime(data.uptime);
  const uptimeShort = byId("uptime-short");
  if (uptimeShort) uptimeShort.textContent = formatUptimeShort(data.uptime);
  renderMetrics(data);
  drawSparks(data.history);
  const dockerSummary = byId("docker-summary");
  dockerSummary.textContent = docker.stats_error ?? "";
  dockerSummary.hidden = !dockerSummary.textContent;
  const disks = data.disks.map(renderDisk);
  byId("disks").replaceChildren(...(disks.length ? disks : [element("li", "Нет данных о дисках", "empty")]));
  const containers = docker.containers.map(renderContainer);
  if (!containers.length) {
    containers.push(element("li", docker.error ?? "Нет запущенных контейнеров", "empty"));
  }
  byId("container-list").replaceChildren(...containers);

  const updated = new Date(data.updated_at);
  const stamp = time.format(updated).replace(",", "");
  if (Date.now() - updated.getTime() > 60_000) {
    connection("error", `Данные устарели (${stamp})`);
  } else {
    connection("ok", `На связи (${stamp})`);
  }
}

let fetching = false;
let hasData = false;

async function refresh(manual = false) {
  if (fetching) return;
  fetching = true;
  if (manual) refreshButton.disabled = true;
  try {
    const response = await fetch("/api/status", {
      cache: "no-store",
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    render(await response.json());
    hasData = true;
  } catch {
    connection("error", "Нет свежих данных");
  } finally {
    fetching = false;
    refreshButton.disabled = false;
  }
}

refreshButton.addEventListener("click", () => refresh(true));
window.setInterval(refresh, 5000);
refresh();
