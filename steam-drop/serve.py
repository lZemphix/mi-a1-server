"""Steam Drop — учёт еженедельных дропов Steam Market (порт 8133).

Неделя фарма: среда 00:00 → понедельник 23:59, во вторник начинается новый дроп.
Данные в SQLite, напоминания — через telegram-notify (127.0.0.1:8131).
"""
import argparse
import http.client
import ipaddress
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Event, Thread
from urllib.parse import quote, parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB_PATH = ROOT / "drop.db"
NOTIFY_URL = "http://127.0.0.1:8131/api/send"
WED = 2  # datetime.weekday(): 0=Пн ... 2=Ср
FARM_DAYS = 7  # ср 00:00 → вт 23:59, в среду 00:00 новый дроп
QUALITIES = ("Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred")

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/analytics": ("analytics.html", "text/html; charset=utf-8"),
    "/analytics.js": ("analytics.js", "text/javascript; charset=utf-8"),
    "/inventory": ("inventory.html", "text/html; charset=utf-8"),
    "/inventory.js": ("inventory.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/theme.css": ("theme.css", "text/css; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS drops (
    id INTEGER PRIMARY KEY,
    item_name TEXT NOT NULL,
    quality TEXT NOT NULL DEFAULT '',
    week_start INTEGER,
    goal_name TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    account_id INTEGER,
    price REAL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS goal (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    item_name TEXT NOT NULL,
    quality TEXT NOT NULL DEFAULT '',
    price REAL,
    updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY,
    item_name TEXT NOT NULL,
    quality TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS weeks (
    week_start INTEGER PRIMARY KEY,
    drop_completed INTEGER NOT NULL DEFAULT 0,
    completed_at INTEGER,
    completed_item INTEGER,
    notified_day INTEGER,
    attempted INTEGER
);
CREATE TABLE IF NOT EXISTS prefs (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    reminders INTEGER NOT NULL DEFAULT 1,
    reminder_time TEXT NOT NULL DEFAULT '09:00'
);
CREATE TABLE IF NOT EXISTS catalog (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT '',
    rarity TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    wears TEXT NOT NULL DEFAULT '',
    hash_name TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS catalog_by_name ON catalog (name);
CREATE TABLE IF NOT EXISTS prices (
    hash_name TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    checked INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO prefs (id, reminders, reminder_time) VALUES (1, 1, '09:00');
"""

PROXY = "http://127.0.0.1:10809"
SKINS_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
CRATES_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/crates.json"
STEAM_PRICE = "https://steamcommunity.com/market/priceoverview/"
USER_AGENT = "Mozilla/5.0 (X11; Linux aarch64) SteamDrop/1.0"
PRICE_TTL = 6 * 3600
OPENER = None


# --- время ---

def week_start(now=None):
    """Начало текущего цикла: среда 00:00 (локальное время)."""
    now = datetime.now() if now is None else now
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight - timedelta(days=(midnight.weekday() - WED) % 7)


def week_info(now=None):
    now = datetime.now() if now is None else now
    start = week_start(now)
    reset = start + timedelta(days=FARM_DAYS)  # среда 00:00 — новый дроп
    left = max(0, int((reset - now).total_seconds()))
    hours = left // 3600
    return {
        "start": int(start.timestamp()),
        "reset": int(reset.timestamp()),
        "start_label": f"{start:%d.%m}",
        "end_label": f"{(reset - timedelta(days=1)):%d.%m}",
        "reset_label": f"{reset:%d.%m}",
        "number": start.isocalendar().week,
        "days_left": hours // 24,
        "hours_left": hours % 24,
        "minutes_left": (left % 3600) // 60,
        "day": (now.date() - start.date()).days,
    }


def parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def week_label(value, now=None):
    """'№49 · ср 02.12.26 — вт 08.12.26' по метке начала недели."""
    try:
        start = datetime.fromtimestamp(int(value))
    except (TypeError, ValueError, OSError):
        return ""
    end = start + timedelta(days=FARM_DAYS - 1)
    number = start.isocalendar().week
    return f"№{number} · {start:%d.%m.%y} — {end:%d.%m.%y}"


def week_of(date, now=None):
    """Неделя (среда—вторник), в которую попадает указанная дата."""
    now = datetime.now() if now is None else now
    start = week_start(date)
    end = start + timedelta(days=FARM_DAYS - 1)
    number = start.isocalendar().week
    return {
        "start": int(start.timestamp()),
        "number": number,
        "label": f"№{number} · {start:%d.%m.%y} — {end:%d.%m.%y}",
        "future": date.date() > now.date(),
    }


# --- БД ---

def connect(path):
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        with conn:
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(weeks)")}
            if "attempted" not in columns:
                conn.execute("ALTER TABLE weeks ADD COLUMN attempted INTEGER")
            drops = {row["name"] for row in conn.execute("PRAGMA table_info(drops)")}
            for column, kind in (("week_start", "INTEGER"), ("account_id", "INTEGER"), ("price", "REAL")):
                if column not in drops:
                    conn.execute(f"ALTER TABLE drops ADD COLUMN {column} {kind}")
            if not conn.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                conn.execute(
                    "INSERT INTO accounts (name, created_at) VALUES (?, ?)", ("Основной", int(time.time()))
                )
            if "target_date" in drops:
                # переносим старые точные даты в неделю, колонку оставляем пустой
                for row in conn.execute(
                    "SELECT id, target_date FROM drops WHERE target_date IS NOT NULL AND target_date<>''"
                ).fetchall():
                    date = parse_date(row["target_date"])
                    if date:
                        conn.execute(
                            "UPDATE drops SET week_start=? WHERE id=? AND week_start IS NULL",
                            (int(week_start(date).timestamp()), row["id"]),
                        )
                    conn.execute("UPDATE drops SET target_date='' WHERE id=?", (row["id"],))
    finally:
        conn.close()


# --- каталог CS2 и цены ---

ICONS = {}
ICONS_LIMIT = 160


def opener():
    global OPENER
    if OPENER is None:
        OPENER = build_opener(ProxyHandler({"http": PROXY, "https": PROXY}))
    return OPENER


def fetch(url, timeout=60):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with opener().open(request, timeout=timeout) as response:
        return response.read()


def refresh_catalog(path):
    """Скачивает каталог скинов и кейсов CS2 и заменяет таблицу catalog."""
    skins = json.loads(fetch(SKINS_URL, 180))
    crates = json.loads(fetch(CRATES_URL, 180))
    rows = []
    for skin in skins:
        name = (skin.get("name") or "").strip()
        if not name:
            continue
        rarity = skin.get("rarity") or {}
        wears = ",".join(
            item.get("name", "") for item in (skin.get("wears") or []) if isinstance(item, dict)
        )
        rows.append((name, "skin", rarity.get("name") or "", rarity.get("color") or "",
                     skin.get("image") or "", wears, ""))
    for crate in crates:
        name = (crate.get("name") or "").strip()
        if not name:
            continue
        rarity = crate.get("rarity") or {}
        rows.append((name, "crate", rarity.get("name") or "", rarity.get("color") or "",
                     crate.get("image") or "", "", crate.get("market_hash_name") or ""))
    with connect(path) as conn:
        conn.execute("DELETE FROM catalog")
        conn.executemany(
            "INSERT OR REPLACE INTO catalog (name, kind, rarity, color, image, wears, hash_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", rows,
        )
        conn.execute(
            "INSERT INTO meta (key, value) VALUES ('catalog_updated', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(int(time.time())),)
        )
    print(f"Catalog loaded: {len(rows)} items", flush=True)
    return len(rows)


def catalog_state(path):
    with connect(path) as conn:
        count = conn.execute("SELECT count(*) FROM catalog").fetchone()[0]
        row = conn.execute("SELECT value FROM meta WHERE key='catalog_updated'").fetchone()
    return {"count": count, "updated": int(row["value"]) if row else None}


def catalog_loop(path):
    try:
        refresh_catalog(path)
    except Exception as error:  # noqa: BLE001 — каталог не должен ронять сервис
        print(f"Catalog load failed: {type(error).__name__}", flush=True)


def catalog_updater(path):
    """Обновляет каталог при старте (если пуст или старше недели) и проверяет раз в сутки."""
    while True:
        delay = 24 * 3600
        try:
            info = catalog_state(path)
            if not info["count"] or int(time.time()) - (info["updated"] or 0) > 7 * 86400:
                refresh_catalog(path)
        except Exception as error:  # noqa: BLE001
            # прокси может быть ещё не поднят после загрузки — повторяем через полчаса
            print(f"Catalog refresh failed: {type(error).__name__}", flush=True)
            delay = 1800
        time.sleep(delay)


def steam_price(path, name, quality=""):
    """Цена по market_hash_name с кэшем на 6 часов."""
    with connect(path) as conn:
        row = conn.execute("SELECT wears, hash_name FROM catalog WHERE name=?", (name,)).fetchone()
    hash_name = name
    if row is not None:
        wears = [wear for wear in (row["wears"] or "").split(",") if wear]
        if quality and (not wears or quality in wears):
            hash_name = f"{name} ({quality})"
        elif row["hash_name"]:
            hash_name = row["hash_name"]
    now = int(time.time())
    with connect(path) as conn:
        cached = conn.execute(
            "SELECT payload, checked FROM prices WHERE hash_name=?", (hash_name,)
        ).fetchone()
    if cached and now - cached["checked"] < PRICE_TTL:
        data = json.loads(cached["payload"])
        if "lowest_value" not in data:
            data["lowest_value"] = parse_price(data.get("lowest"))
        if "median_value" not in data:
            data["median_value"] = parse_price(data.get("median"))
        return {**data, "cached": True, "hash_name": hash_name}
    url = f"{STEAM_PRICE}?appid=730&currency=5&market_hash_name={quote(hash_name)}"
    try:
        payload = json.loads(fetch(url, 20))
    except Exception as error:  # noqa: BLE001 — цена не критична
        return {"ok": False, "error": type(error).__name__, "hash_name": hash_name}
    if not isinstance(payload, dict) or not payload.get("success"):
        return {"ok": False, "error": "not_found", "hash_name": hash_name}
    data = {
        "ok": True,
        "lowest": payload.get("lowest_price"),
        "median": payload.get("median_price"),
        "volume": payload.get("volume"),
        "lowest_value": parse_price(payload.get("lowest_price")),
        "median_value": parse_price(payload.get("median_price")),
    }
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO prices (hash_name, payload, checked) VALUES (?, ?, ?) "
            "ON CONFLICT(hash_name) DO UPDATE SET payload=excluded.payload, checked=excluded.checked",
            (hash_name, json.dumps(data, ensure_ascii=False), now),
        )
    return {**data, "cached": False, "hash_name": hash_name}


def icon_bytes(path, item_id):
    cached = ICONS.get(item_id)
    if cached is not None:
        return cached
    with connect(path) as conn:
        row = conn.execute("SELECT image FROM catalog WHERE id=?", (item_id,)).fetchone()
    if row is None or not row["image"]:
        return None
    try:
        data = fetch(row["image"], 20)
    except Exception:  # noqa: BLE001
        return None
    if len(data) > 512 * 1024 or not data:
        return None
    if len(ICONS) >= ICONS_LIMIT:
        ICONS.clear()
    ICONS[item_id] = data
    return data


def parse_price(text):
    """'2 262,79 руб.' -> 2262.79"""
    if not text:
        return None
    match = re.search(r"\d[\d\s\u00a0]*(?:[.,]\d+)?", str(text))
    if match is None:
        return None
    clean = match.group(0).replace(" ", "").replace("\u00a0", "").replace(",", ".")
    try:
        return float(clean)
    except ValueError:
        return None


COMMISSION = 0.85  # Steam забирает 15% с продажи


def goal_state(path):
    with connect(path) as conn:
        row = conn.execute(
            "SELECT g.item_name, g.quality, g.price, g.updated, c.id AS catalog_id, "
            "c.color, c.wears FROM goal g LEFT JOIN catalog c ON c.name = g.item_name WHERE g.id = 1"
        ).fetchone()
        earned = conn.execute(
            "SELECT COALESCE(SUM(price), 0) FROM drops WHERE price IS NOT NULL"
        ).fetchone()[0]
    earned = round(float(earned or 0), 2)
    if row is None:
        return {"goal": None, "earned": earned, "progress": 0.0, "remaining": 0.0, "commission": 15}
    price = row["price"]
    required = round(price / COMMISSION, 2) if price else None
    progress = min(1.0, earned / required) if required else 0.0
    return {
        "goal": {
            "item_name": row["item_name"],
            "quality": row["quality"],
            "price": price,
            "required": required,
            "updated": row["updated"],
            "icon": f"/api/icon?id={row['catalog_id']}" if row["catalog_id"] else "",
            "color": row["color"] or "",
            "wears": [wear for wear in (row["wears"] or "").split(",") if wear],
        },
        "earned": earned,
        "progress": round(progress, 4),
        "remaining": round(max(0.0, (required or 0.0) - earned), 2),
        "commission": 15,
    }


def price_of(path, name, quality=""):
    try:
        data = steam_price(path, name, quality)
    except Exception:  # noqa: BLE001 — цена не должна ломать добавление
        return None
    if not data.get("ok"):
        return None
    return parse_price(data.get("lowest"))


# --- напоминания ---

def notify(text):
    """Отправка через telegram-notify. Прокси до Telegram медленный — ждём до минуты."""
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", 8131, timeout=120)
    try:
        conn.request("POST", "/api/send", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            return False
        try:
            return bool(json.loads(response.read()).get("ok"))
        except (ValueError, AttributeError):
            return False
    finally:
        conn.close()


def reminder_text(info, left):
    lines = [
        "🔔 <b>Steam Drop</b>",
        f"Неделя {info['start_label']} — {info['end_label']}: дроп ещё не выбит.",
    ]
    if left:
        lines.append(f"Осталось дней: <b>{left}</b>")
    else:
        lines.append("Сегодня последний день — не забудь отметить дроп.")
    return "\n".join(lines)


def send_reminder(path, info, left):
    """Отправка в отдельном потоке: прокси до Telegram отвечает ~80 секунд."""
    try:
        sent = notify(reminder_text(info, left))
    except OSError as error:
        print(f"Reminder send failed: {type(error).__name__}", flush=True)
        return
    if not sent:
        print("Reminder not delivered, retry in 30 min", flush=True)
        return
    today = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    with connect(path) as conn:
        conn.execute(
            "UPDATE weeks SET notified_day=? WHERE week_start=?", (today, info["start"])
        )
    print("Reminder delivered", flush=True)


def check_reminders(path):
    now = datetime.now()
    info = week_info(now)
    with connect(path) as conn:
        prefs = conn.execute("SELECT reminders, reminder_time FROM prefs WHERE id=1").fetchone()
        if not prefs or not prefs["reminders"]:
            return False
        if now.strftime("%H:%M") < (prefs["reminder_time"] or "09:00"):
            return False
        row = conn.execute(
            "SELECT drop_completed, notified_day, attempted FROM weeks WHERE week_start=?", (info["start"],)
        ).fetchone()
        if row and row["drop_completed"]:
            return False
        today = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        if row and row["notified_day"] and row["notified_day"] >= today:
            return False
        # Не долбим Telegram при сбое прокси — следующая попытка через полчаса.
        if row and row["attempted"] and int(time.time()) - row["attempted"] < 1800:
            return False
        conn.execute(
            "INSERT INTO weeks (week_start, drop_completed, attempted) VALUES (?, 0, ?) "
            "ON CONFLICT(week_start) DO UPDATE SET attempted=excluded.attempted",
            (info["start"], int(time.time())),
        )
        left = info["days_left"]
    Thread(target=send_reminder, args=(path, info, left), daemon=True).start()
    return True


def reminder_loop(stop, path):
    while not stop.wait(30):
        try:
            check_reminders(path)
        except Exception as error:  # noqa: BLE001 - поток не должен падать
            print(f"Reminder failed: {type(error).__name__}", flush=True)


# --- HTTP ---

class DropServer(ThreadingHTTPServer):
    def __init__(self, address, network, db_path):
        self.network = network
        self.db_path = db_path
        self.allowed_host = f"{address[0]}:{address[1]}"
        self.workers = BoundedSemaphore(16)
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        try:
            allowed = ipaddress.IPv4Address(client_address[0]) in self.network
        except ValueError:
            allowed = False
        return allowed and self.workers.acquire(blocking=False)

    def process_request(self, request, client_address):
        request.settimeout(20)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.workers.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.workers.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "SteamDrop/1.0"

    def log_message(self, format, *args):
        pass

    # --- общее ---

    def host_allowed(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return False
        return True

    def read_json(self, limit=16384):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= limit:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, OSError):
            raise ValueError("bad request")

    def reply(self, status, body, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def json_reply(self, status, data):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def error(self, status, message):
        self.json_reply(status, {"error": message})

    # --- чтение данных ---

    def state(self):
        info = week_info()
        with connect(self.server.db_path) as conn:
            items = [dict(row) for row in conn.execute(
                "SELECT d.id, d.item_name, d.quality, d.week_start, d.status, d.account_id, d.price, "
                "a.name AS account_name, c.id AS catalog_id, c.color AS catalog_color, "
                "c.wears AS catalog_wears, c.kind AS catalog_kind "
                "FROM drops d LEFT JOIN accounts a ON a.id = d.account_id "
                "LEFT JOIN catalog c ON c.name = d.item_name "
                "ORDER BY d.week_start DESC, d.id DESC"
            )]
            accounts = [dict(row) for row in conn.execute("SELECT id, name FROM accounts ORDER BY id")]
            templates = [dict(row) for row in conn.execute(
                "SELECT id, item_name, quality FROM templates ORDER BY item_name"
            )]
            if templates:
                names = [item["item_name"] for item in templates]
                slots = ", ".join("?" for _ in names)
                meta = {row["name"]: row for row in conn.execute(
                    f"SELECT name, id, color, wears FROM catalog WHERE name IN ({slots})", names
                )}
                for entry in templates:
                    found = meta.get(entry["item_name"])
                    entry["icon"] = f"/api/icon?id={found['id']}" if found else ""
                    entry["color"] = found["color"] if found else ""
                    entry["wears"] = [wear for wear in (found["wears"] or "").split(",") if wear] if found else []
            week = conn.execute(
                "SELECT drop_completed, completed_at, completed_item FROM weeks WHERE week_start=?",
                (info["start"],),
            ).fetchone()
            prefs = conn.execute("SELECT reminders, reminder_time FROM prefs WHERE id=1").fetchone()
        for item in items:
            item["week_label"] = week_label(item["week_start"]) or "без недели"
            item["in_week"] = item["week_start"] == info["start"]
            item["icon"] = f"/api/icon?id={item['catalog_id']}" if item["catalog_id"] else ""
            item["color"] = item["catalog_color"] or ""
            item["wears"] = [wear for wear in (item["catalog_wears"] or "").split(",") if wear]
            item["kind"] = item["catalog_kind"] or ""
        return {
            "week": info,
            "items": items,
            "accounts": accounts,
            "goal": goal_state(self.server.db_path),
            "templates": templates,
            "catalog": catalog_state(self.server.db_path),
            "completed": bool(week["drop_completed"]) if week else False,
            "completed_at": week["completed_at"] if week else None,
            "completed_item": week["completed_item"] if week else None,
            "reminders": {"enabled": bool(prefs["reminders"]), "time": prefs["reminder_time"]} if prefs else
                         {"enabled": False, "time": "09:00"},
            "qualities": list(QUALITIES),
        }

    # --- GET ---

    def do_GET(self):
        if not self.host_allowed():
            return
        try:
            url = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        path = url.path

        if path == "/api/goal":
            self.json_reply(HTTPStatus.OK, goal_state(self.server.db_path))
            return

        if path == "/api/accounts":
            with connect(self.server.db_path) as conn:
                accounts = [dict(row) for row in conn.execute("SELECT id, name FROM accounts ORDER BY id")]
            self.json_reply(HTTPStatus.OK, accounts)
            return

        if path in ("/api/state", "/api/week", "/api/items", "/api/status"):
            try:
                data = self.state()
            except sqlite3.Error:
                self.error(HTTPStatus.SERVICE_UNAVAILABLE, "Хранилище недоступно.")
                return
            if path == "/api/state":
                self.json_reply(HTTPStatus.OK, data)
            elif path == "/api/week":
                self.json_reply(HTTPStatus.OK, {
                    "week": data["week"], "completed": data["completed"],
                    "days_left": data["week"]["days_left"],
                    "hours_left": data["week"]["hours_left"],
                    "items": [item for item in data["items"] if item["in_week"]],
                })
            elif path == "/api/items":
                self.json_reply(HTTPStatus.OK, data["items"])
            else:
                self.json_reply(HTTPStatus.OK, {
                    "service": "steam-drop",
                    "status": "running",
                    "week": data["week"]["start_label"],
                    "days_left": data["week"]["days_left"],
                    "items": len(data["items"]),
                    "completed": data["completed"],
                    "reminders": data["reminders"],
                })
            return

        match = re.fullmatch(r"/api/items/(\d+)", path)
        if match:
            with connect(self.server.db_path) as conn:
                row = conn.execute(
                    "SELECT d.id, d.item_name, d.quality, d.week_start, d.status, d.account_id, d.price, "
                    "a.name AS account_name, c.id AS catalog_id, c.color AS catalog_color, "
                    "c.wears AS catalog_wears, c.kind AS catalog_kind "
                    "FROM drops d LEFT JOIN accounts a ON a.id = d.account_id "
                    "LEFT JOIN catalog c ON c.name = d.item_name WHERE d.id=?",
                    (int(match.group(1)),),
                ).fetchone()
            if row is None:
                self.error(HTTPStatus.NOT_FOUND, "Предмет не найден.")
            else:
                item = dict(row)
                item["week_label"] = week_label(item["week_start"]) or "без недели"
                item["icon"] = f"/api/icon?id={item['catalog_id']}" if item["catalog_id"] else ""
                item["color"] = item["catalog_color"] or ""
                item["wears"] = [wear for wear in (item["catalog_wears"] or "").split(",") if wear]
                item["kind"] = item["catalog_kind"] or ""
                self.json_reply(HTTPStatus.OK, item)
            return

        if path == "/api/search":
            query = (parse_qs(url.query, max_num_fields=2).get("q", [""])[0] or "").strip()
            data = catalog_state(self.server.db_path)
            if len(query) < 2:
                self.json_reply(HTTPStatus.OK, {"items": [], "catalog": data})
                return
            like = "%" + query.replace("%", "").replace("_", "") + "%"
            try:
                with connect(self.server.db_path) as conn:
                    rows = conn.execute(
                        "SELECT id, name, kind, rarity, color, wears FROM catalog "
                        "WHERE name LIKE ? ORDER BY length(name), name LIMIT 25", (like,)
                    ).fetchall()
            except sqlite3.Error:
                self.error(HTTPStatus.SERVICE_UNAVAILABLE, "Каталог недоступен.")
                return
            items = [{
                "id": row["id"], "name": row["name"], "kind": row["kind"],
                "rarity": row["rarity"], "color": row["color"],
                "wears": [wear for wear in (row["wears"] or "").split(",") if wear],
                "icon": f"/api/icon?id={row['id']}",
            } for row in rows]
            self.json_reply(HTTPStatus.OK, {"items": items, "catalog": data})
            return

        if path == "/api/week-of":
            args = parse_qs(url.query, max_num_fields=2)
            raw = (args.get("date", [""])[0] or "").strip()
            date = parse_date(raw)
            if date is None:
                self.error(HTTPStatus.BAD_REQUEST, "Дата в формате ГГГГ-ММ-ДД.")
                return
            self.json_reply(HTTPStatus.OK, week_of(date))
            return

        if path == "/api/price":
            args = parse_qs(url.query, max_num_fields=3)
            name = (args.get("name", [""])[0] or "").strip()
            quality = (args.get("quality", [""])[0] or "").strip()
            if not name:
                self.error(HTTPStatus.BAD_REQUEST, "Нужно название.")
                return
            self.json_reply(HTTPStatus.OK, steam_price(self.server.db_path, name, quality))
            return

        if path == "/api/icon":
            args = parse_qs(url.query, max_num_fields=2)
            try:
                item_id = int(args.get("id", ["0"])[0] or 0)
            except (TypeError, ValueError):
                item_id = 0
            data = icon_bytes(self.server.db_path, item_id)
            if data is None:
                self.reply(HTTPStatus.NOT_FOUND, b"", "image/png")
            else:
                self.reply(HTTPStatus.OK, data, "image/png")
            return

        asset = ASSETS.get(path)
        if asset is not None and not url.query:
            name, content_type = asset
            target = WEB / name
            if target.is_file():
                self.reply(HTTPStatus.OK, target.read_bytes(), content_type)
                return
        self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

    # --- POST ---

    def do_POST(self):
        if not self.host_allowed():
            return
        path = urlsplit(self.path).path
        try:
            payload = self.read_json()
        except ValueError:
            self.error(HTTPStatus.BAD_REQUEST, "Не удалось прочитать запрос.")
            return
        try:
            if path == "/api/items":
                self.add_item(payload)
            elif path == "/api/week/complete":
                self.complete_week(payload)
            elif path == "/api/templates":
                self.add_template(payload)
            elif path == "/api/reminders":
                self.save_reminders(payload)
            elif path == "/api/catalog/refresh":
                Thread(target=catalog_loop, args=(self.server.db_path,), daemon=True).start()
                self.json_reply(HTTPStatus.OK, {"started": True})
            elif path == "/api/accounts":
                self.add_account(payload)
            elif path == "/api/goal":
                self.save_goal(payload)
            else:
                self.error(HTTPStatus.NOT_FOUND, "Не найдено.")
        except sqlite3.IntegrityError:
            self.error(HTTPStatus.CONFLICT, "Такая запись уже есть.")
        except sqlite3.Error:
            self.error(HTTPStatus.SERVICE_UNAVAILABLE, "Хранилище недоступно.")

    def add_item(self, payload):
        raw_items = payload.get("items")
        entries = []
        if isinstance(raw_items, list):
            for entry in raw_items[:2]:
                if not isinstance(entry, dict):
                    continue
                name = (entry.get("item_name") or "").strip()
                quality = (entry.get("quality") or "").strip()[:40]
                if 1 <= len(name) <= 120:
                    entries.append((name, quality))
        if not entries:
            name = (payload.get("item_name") or "").strip()
            if not 1 <= len(name) <= 120:
                self.error(HTTPStatus.BAD_REQUEST, "Укажи название предмета.")
                return
            entries.append((name, (payload.get("quality") or "").strip()[:40]))

        week = None
        raw_date = (payload.get("date") or "").strip()
        if raw_date:
            date = parse_date(raw_date)
            if date is None:
                self.error(HTTPStatus.BAD_REQUEST, "Дата в формате ГГГГ-ММ-ДД.")
                return
            if date.date() > datetime.now().date():
                self.error(HTTPStatus.BAD_REQUEST, "Дата ещё не наступила.")
                return
            week = int(week_start(date).timestamp())
        else:
            value = payload.get("week_start")
            try:
                week = int(value) if value not in (None, "", 0) else None
            except (TypeError, ValueError):
                self.error(HTTPStatus.BAD_REQUEST, "Проверь дату.")
                return

        account_id = payload.get("account_id")
        try:
            account_id = int(account_id) if account_id not in (None, "", 0) else None
        except (TypeError, ValueError):
            account_id = None

        # цены считаем до записи, чтобы не держать блокировку БД
        priced = [(name, quality, price_of(self.server.db_path, name, quality)) for name, quality in entries]

        now = int(time.time())
        ids = []
        with connect(self.server.db_path) as conn:
            if account_id is not None:
                exists = conn.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone()
                if exists is None:
                    account_id = None
            for name, quality, price in priced:
                cursor = conn.execute(
                    "INSERT INTO drops (item_name, quality, week_start, status, account_id, price, "
                    "created_at, updated_at) VALUES (?, ?, ?, 'dropped', ?, ?, ?, ?)",
                    (name, quality, week, account_id, price, now, now),
                )
                ids.append(cursor.lastrowid)
            if week is not None:
                # предметы уже выбиты: закрываем именно их неделю, а не текущую
                conn.execute(
                    "INSERT INTO weeks (week_start, drop_completed, completed_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(week_start) DO UPDATE SET drop_completed=1, "
                    "completed_at=COALESCE(weeks.completed_at, excluded.completed_at)",
                    (week, now),
                )
        self.json_reply(HTTPStatus.OK, {"ids": ids, "status": "added"})

    def complete_week(self, payload):
        info = week_info()
        completed = 1 if payload.get("completed", True) else 0
        item = payload.get("item_id")
        try:
            item = int(item) if item is not None else None
        except (TypeError, ValueError):
            item = None
        with connect(self.server.db_path) as conn:
            conn.execute(
                "INSERT INTO weeks (week_start, drop_completed, completed_at, completed_item) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(week_start) DO UPDATE SET "
                "drop_completed=excluded.drop_completed, completed_at=excluded.completed_at, "
                "completed_item=excluded.completed_item",
                (info["start"], completed, int(time.time()) if completed else None, item if completed else None),
            )
            if completed and item is not None:
                conn.execute(
                    "UPDATE drops SET status='dropped', updated_at=? WHERE id=?", (int(time.time()), item)
                )
        self.json_reply(HTTPStatus.OK, {"completed": bool(completed), "week": info["start_label"]})

    def add_account(self, payload):
        name = (payload.get("name") or "").strip()
        if not 1 <= len(name) <= 60:
            self.error(HTTPStatus.BAD_REQUEST, "Укажи название аккаунта.")
            return
        with connect(self.server.db_path) as conn:
            cursor = conn.execute(
                "INSERT INTO accounts (name, created_at) VALUES (?, ?)", (name, int(time.time()))
            )
        self.json_reply(HTTPStatus.OK, {"id": cursor.lastrowid, "name": name})

    def save_goal(self, payload):
        name = (payload.get("item_name") or "").strip()
        if not 1 <= len(name) <= 120:
            self.error(HTTPStatus.BAD_REQUEST, "Выбери предмет из поиска.")
            return
        quality = (payload.get("quality") or "").strip()[:40]
        price = price_of(self.server.db_path, name, quality)
        with connect(self.server.db_path) as conn:
            conn.execute(
                "INSERT INTO goal (id, item_name, quality, price, updated) VALUES (1, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET item_name=excluded.item_name, quality=excluded.quality, "
                "price=excluded.price, updated=excluded.updated",
                (name, quality, price, int(time.time())),
            )
        self.json_reply(HTTPStatus.OK, goal_state(self.server.db_path))

    def add_template(self, payload):
        name = (payload.get("item_name") or "").strip()
        if not 1 <= len(name) <= 120:
            self.error(HTTPStatus.BAD_REQUEST, "Укажи название предмета.")
            return
        quality = (payload.get("quality") or "").strip()[:40]
        with connect(self.server.db_path) as conn:
            row = conn.execute("SELECT id FROM templates WHERE item_name=?", (name,)).fetchone()
            if row is not None:
                conn.execute("UPDATE templates SET quality=? WHERE id=?", (quality, row["id"]))
                self.json_reply(HTTPStatus.OK, {"id": row["id"], "updated": True})
                return
            cursor = conn.execute(
                "INSERT INTO templates (item_name, quality, created_at) VALUES (?, ?, ?)",
                (name, quality, int(time.time())),
            )
        self.json_reply(HTTPStatus.OK, {"id": cursor.lastrowid, "created": True})

    def save_reminders(self, payload):
        enabled = 1 if payload.get("enabled") else 0
        moment = (payload.get("time") or "09:00").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", moment):
            self.error(HTTPStatus.BAD_REQUEST, "Время в формате ЧЧ:ММ.")
            return
        with connect(self.server.db_path) as conn:
            conn.execute("UPDATE prefs SET reminders=?, reminder_time=? WHERE id=1", (enabled, moment))
        self.json_reply(HTTPStatus.OK, {"enabled": bool(enabled), "time": moment})

    # --- PUT ---

    def do_PUT(self):
        if not self.host_allowed():
            return
        path = urlsplit(self.path).path
        match = re.fullmatch(r"/api/items/(\d+)", path)
        if not match:
            self.error(HTTPStatus.NOT_FOUND, "Не найдено.")
            return
        try:
            payload = self.read_json()
        except ValueError:
            self.error(HTTPStatus.BAD_REQUEST, "Не удалось прочитать запрос.")
            return
        drop_id = int(match.group(1))
        with connect(self.server.db_path) as conn:
            row = conn.execute("SELECT * FROM drops WHERE id=?", (drop_id,)).fetchone()
            if row is None:
                self.error(HTTPStatus.NOT_FOUND, "Предмет не найден.")
                return
            name = (payload.get("item_name") or row["item_name"]).strip()
            if not 1 <= len(name) <= 120:
                self.error(HTTPStatus.BAD_REQUEST, "Проверь название.")
                return
            quality = (payload.get("quality", row["quality"]) or "").strip()[:40]
            week = row["week_start"]
            if "date" in payload:
                raw_date = (payload.get("date") or "").strip()
                if raw_date:
                    date = parse_date(raw_date)
                    if date is None:
                        self.error(HTTPStatus.BAD_REQUEST, "Дата в формате ГГГГ-ММ-ДД.")
                        return
                    if date.date() > datetime.now().date():
                        self.error(HTTPStatus.BAD_REQUEST, "Дата ещё не наступила.")
                        return
                    week = int(week_start(date).timestamp())
                else:
                    week = None
            elif "week_start" in payload:
                value = payload.get("week_start")
                try:
                    week = int(value) if value not in (None, "", 0) else None
                except (TypeError, ValueError):
                    self.error(HTTPStatus.BAD_REQUEST, "Проверь дату.")
                    return
            goal = (payload.get("goal_name", row["goal_name"]) or "").strip()[:80]
            try:
                priority = max(0, min(99, int(payload.get("priority", row["priority"]) or 0)))
            except (TypeError, ValueError):
                priority = row["priority"]
            status = (payload.get("status") or row["status"]).strip()[:20]

            account_id = row["account_id"]
            if "account_id" in payload:
                value = payload.get("account_id")
                try:
                    account_id = int(value) if value not in (None, "", 0) else None
                except (TypeError, ValueError):
                    account_id = None
                if account_id is not None:
                    exists = conn.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone()
                    if exists is None:
                        account_id = None

            price = row["price"]
            if name != row["item_name"] or quality != row["quality"]:
                price = price_of(self.server.db_path, name, quality)

            conn.execute(
                "UPDATE drops SET item_name=?, quality=?, week_start=?, goal_name=?, priority=?, "
                "status=?, account_id=?, price=?, updated_at=? WHERE id=?",
                (name, quality, week, goal, priority, status, account_id, price, int(time.time()), drop_id),
            )
            if week is not None:
                conn.execute(
                    "INSERT INTO weeks (week_start, drop_completed, completed_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(week_start) DO UPDATE SET drop_completed=1, "
                    "completed_at=COALESCE(weeks.completed_at, excluded.completed_at)",
                    (week, int(time.time())),
                )
        self.json_reply(HTTPStatus.OK, {"id": drop_id, "status": "updated"})

    # --- DELETE ---

    def do_DELETE(self):
        if not self.host_allowed():
            return
        path = urlsplit(self.path).path
        if path == "/api/goal":
            with connect(self.server.db_path) as conn:
                conn.execute("DELETE FROM goal WHERE id=1")
            self.json_reply(HTTPStatus.OK, {"status": "cleared"})
            return
        match = re.fullmatch(r"/api/accounts/(\d+)", path)
        if match:
            account_id = int(match.group(1))
            with connect(self.server.db_path) as conn:
                conn.execute("UPDATE drops SET account_id=NULL WHERE account_id=?", (account_id,))
                conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
            self.json_reply(HTTPStatus.OK, {"status": "deleted"})
            return
        for pattern, table in (
            (r"/api/items/(\d+)", "drops"),
            (r"/api/templates/(\d+)", "templates"),
        ):
            match = re.fullmatch(pattern, path)
            if not match:
                continue
            with connect(self.server.db_path) as conn:
                conn.execute(f"DELETE FROM {table} WHERE id=?", (int(match.group(1)),))
            self.json_reply(HTTPStatus.OK, {"status": "deleted"})
            return
        self.error(HTTPStatus.NOT_FOUND, "Не найдено.")


def main():
    parser = argparse.ArgumentParser(description="Steam Drop — недельные дропы Steam Market")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--network", default="127.0.0.0/8")
    parser.add_argument("--port", type=int, default=8133)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()

    init_db(args.db)
    network = ipaddress.IPv4Network(args.network, strict=False)
    stop = Event()
    Thread(target=catalog_updater, args=(args.db,), daemon=True).start()

    with DropServer((str(args.bind), args.port), network, args.db) as server:
        server.timeout = 1
        worker = Thread(target=reminder_loop, args=(stop, args.db), daemon=True)
        worker.start()
        print(f"Steam Drop on http://{server.allowed_host}/", flush=True)
        try:
            while not stop.is_set():
                server.handle_request()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
