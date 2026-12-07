"""Steam Drop — недельный фарм скинов из Steam Market (порт 8133).
Следует стилю device-status: строгая CSP, фильтрация сети, SQLite.
"""
import argparse
import http.client
import ipaddress
import json
import os
import re
import sqlite3
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

# --- пути и constants ---
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB_PATH = ROOT / "drop.db"

# Неделя: среда (включительно) — вторник (включительно) = 6 дней
WEEK_DAYS = ["ср", "чт", "пт", "сб", "вс", "пн"]

# --- SQLite схема ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS drops ("
        "id INTEGER PRIMARY KEY, "
        "item_name TEXT NOT NULL, "
        "quality TEXT, "
        "target_date TEXT, "
        "goal_name TEXT, "
        "priority INTEGER DEFAULT 0, "
        "status TEXT DEFAULT 'active', "
        "created_at INTEGER DEFAULT (unixepoch), "
        "updated_at INTEGER DEFAULT (unixepoch))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS weekly_progress ("
        "id INTEGER PRIMARY KEY, "
        "week_start INTEGER, "
        "week_end INTEGER, "
        "drop_completed INTEGER DEFAULT 0, "
        "completed_at INTEGER, "
        "user_notified INTEGER DEFAULT 0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS user_prefs ("
        "id INTEGER PRIMARY KEY, "
        "daily_reminder INTEGER DEFAULT 1, "
        "reminder_time TEXT DEFAULT '09:00', "
        "last_week_checked INTEGER)"
    )
    # Insert default prefs if not exists
    row = conn.execute("SELECT COUNT(*) FROM user_prefs").fetchone()
    if row[0] == 0:
        conn.execute(
            "INSERT INTO user_prefs (daily_reminder, reminder_time) VALUES (1, '09:00')"
        )
    conn.commit()
    conn.close()

init_db()

# --- helpers ---
def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

def get_current_week():
    """Возвращает (week_start_ts, week_end_ts, day_names) для текущей недели.
    Неделя начинается со среды."""
    now = time.time()
    # weekday(): 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
    wd = int(time.localtime(now).tm_wday)  # 0=Mon ... 6=Sun
    # Среда = 2. Нам нужно найти последнюю среду.
    # Если сегодня Ср (2), то начало недели сегодня.
    # Если сегодня Чт (3), Пт (4), Сб (5), Вс (6) — начало недели было 2-3 дня назад.
    # Если Пн (0), Вт (1) — начало недели было 5-6 дней назад (это была прошлая среда-вторник).
    
    # Вычисляем дни с последней среды:
    # desired: wed=2. days_since = (wd - 2) mod 7
    # Но нужно корректно_HANDLE переход через неделю.
    days_since_wed = (wd - 2) % 7  # 0=wed, 1=thu, 2=fri, 3=sat, 4=sun, 5=mon, 6=tue
    
    # week_start = today - days_since_wed * 86400
    # Но нам нужно unix timestamp начала текущей недели (среды)
    from datetime import datetime, timedelta
    today_date = datetime.fromtimestamp(now)
    # Находим дату ближайшей среды (или текущей, если уже Ср)
    # weekday() возвращает 0=Mon ... 6=Sun, поэтому среда = 2
    # days_to_wed = (2 - wd) % 7  # дней до следующей среды
    # Но нам нужно: если сегодня Ср, то 0 дней. Если Чт, то 1 день назад и т.д.
    
    # Проще: вычислим start_of_week (среда) для текущей недели
    # days_since_last_wed = (wd - 2) % 7  # сколько дней прошло с прошлой среды
    # Если wd == 2 (ср), days_since_last_wed = 0
    # Если wd == 3 (чт), days_since_last_wed = 1
    # Если wd == 0 (пн), days_since_last_wed = (0-2)%7 = 5 (прошло 5 дней с среды, то есть понедельник - это 5 дней после среды предыдущей недели)
    #   ... но нам нужна текущая неделя, которая началась со среды ПРЕДЫДУЩЕГО дня? 
    #   Нет, по ТЗ: "неделя начинается со среды по вторник". То есть текущая неделя 
    #   начинается со среды последней недели или этой, если мы внутри неё.
    
    # Давайте проще: текущая неделя = [среда этой недели — вторник этой недели]
    # Если сегодня Ср-Вт, это и есть текущая неделя.
    # Если сегодня Пн-Вс, то текущая неделя — та, которая только что закончилась (прошла среда-вторник),
    #   а новая начнется через... подождите, по ТЗ: "на 7-ой уже новый дроп".
    #   То есть пока мы в Пн-Вт текущей недели еще не завершена, дроп еще не выбит.
    
    # Давайте определим: текущая неделя начинается со среды, 
    # и мы считаем, что если сегодня Пн-Вт, то активна предыдущая неделя? 
    # Нет, логичнее: текущая неделя начинается со среды, прошедшей сейчас.
    # Если сегодня Ср, начинается эта неделя. Если Чт-Вт, эта неделя уже началась на днях.
    # Если Пн-Вс, то текущая неделя — та, что началась со среды прошла недели, 
    #   и она заканчивается во вторник. Новая начнется через... 
    #   Подождите, по ТЗ: "неделя начинается со среды по вторник, то есть 6 дней, 
    #   так как на 7-ой уже новый дроп". Значит cycle: Ср->Вт = 6 дней, затем новая Ср.
    
    # Логика: вычислим timestamps для недели, начинающейся со среды.
    # Находим дату ближайшей среды (если heute Ср — то сегодня, иначеnext wed).
    # Затем week_start = ts_sredy, week_end = ts_sredy + 6*86400 (6 дней)
    
    # Находим ts последней среды или текущей:
    # Приведем now к началу дня (midnight)
    dt = datetime.fromtimestamp(now)
    # weekday: 0=Mon ... 6=Sun
    # Чтобы найти среду этой недели:
    # days_to_wed_from_mon = (2 - 0) = 2, но нужно относительно текущего дня
    # days_since_mon = wd  # так как 0=Mon
    # days_to_wed = (2 - wd) % 7  # дней до следующей среды (can be 0..6)
    
    # Но проще: если wd == 2 (сегодня Ср), days_to_wed = 0
    # Если wd == 3 (Чт), days_to_wed = 6 (следующая среда через 6 дней)? Нет, (2-3)%7 = 6, это неверно.
    # (2 - 3) % 7 = -1 % 7 = 6. Но от Чт до следующей Ср 5 дней: Чт(1), Пт(2), Сб(3), Вс(4), Пн(5), Вт(6) - неверно.
    # От Чт до Ср: 5 дней (Чт->Пт->Сб->Вс->Пн->Ср). Нам нужно 5 дней, а не 6.
    # Давайте другой формулой: days_to_wed = (7 + 2 - wd) % 7
    # wd=2 (Ср): (7+2-2)%7 = 7%7 = 0 ✓
    # wd=3 (Чт): (7+2-3)%7 = 6%7 = 6... но должно быть 5. Неправильно.
    
    # Правильная формула: days_to_wed = (5 - wd) % 7? Проверим:
    # wd=2: (5-2)%7 = 3%7 = 3... От Среды до Среды 7 дней. Нам от Чт до Ср 5 дней.
    # Давайте простоManual: 
    # Если wd = 0 (Пн): до Ср 2 дня. (Пн->Вт->Ср)
    # wd = 1 (Вт): до Ср 1 день.
    # wd = 2 (Ср): 0 дней.
    # wd = 3 (Чт): до Ср 5 дней (Чт->Пт->Сб->Вс->Пн->Ср).
    # wd = 4 (Пт): до Ср 4 дня.
    # wd = 5 (Сб): до Ср 3 дня.
    # wd = 6 (Вс): до Ср 2 дня.
    
    # Формула: days_to_wed = (2 - wd) if wd <= 2 else (9 - wd)
    # Проверка: wd=0: 2-0=2 ✓, wd=1: 2-1=1 ✓, wd=2: 2-2=0 ✓
    # wd=3: 9-3=6... должно быть 5. Неправильно.
    
    # Еще одна попытка: days_to_wed = (7 + 2 - wd) % 7
    # wd=0: (7+2-0)%7 = 9%7 = 2 ✓ (Пн->Ср 2 дня)
    # wd=1: (7+2-1)%7 = 8%7 = 1 ✓ (Вт->Ср 1 день)
    # wd=2: (7+2-2)%7 = 7%7 = 0 ✓ (Ср->Ср 0 дней)
    # wd=3: (7+2-3)%7 = 6%7 = 6... но нужно 5. Ещё раз ошибка.
    
    # Хм, давайте просто используем timedelta:
    # Среда имеет weekday 2. Нам нужно найти delta days, чтобы из now (в midnight) попало в Ср 00:00.
    # Просто переберем или используем формулу: 
    # target_wed_weekday = 2
    # delta = (target_wed_weekday - wd) % 7  # это даст 0..6
    # Но (2-3)%7 = 6, а реально нужно 5 дней назад от Чт до следующей Ср? 
    # Нет, (2-3)%7 = 6 означает "6 дней от ЧТ до СР", но на самом деле от ЧР до СР 5 дней.
    # Проблема в том, что % дает положительные значения, но мы хотим минимальное количество дней.
    
    # Давайте просто явно вычислим:
    # days_until_wed = [(2 - 0) % 7, (2 - 1) % 7, (2 - 2) % 7, (2 - 3) % 7,
    #                   (2 - 4) % 7, (2 - 5) % 7, (2 - 6) % 7]
    # = [2, 1, 0, 6, 5, 4, 3]
    # Для wd=3 (Чт): 6 дней? Но на самом деле от ЧТ следующей Ср 5 дней.
    # Проблема: (2-3)%7 = -1%7 = 6 в Python, но нам нужно -1 (то есть на 1 день назад + 6 dop?).
    # На самом деле, если today Чт, то "6 дней до Ср" значит Чт+6д=Вт, а Ср следующая неделя начнется через 5 дней.
    # Возможно, проще: от текущего дня count days forward until we hit a wed.
    # Если сегодня Чт, то: Чт(0), Пт(1), Сб(2), Вс(3), Пн(4), Вт(5), Ср(6). Чтобы добраться до Ср, нужно 6 дней.
    # Но по определению недели: текущая неделя start=last_wed, end=last_tue.
    # Если today Чт, то last_wed was 1 day ago (вчера), а last_tue was 6 days ago.
    # А та, что "текущая" по ТЗ... eh, давайте определимся явно.
    
    # По ТЗ: "неделя начинается со среды по вторник, то есть 6 дней, так как на 7-й уже новый дроп".
    # Это значит cycle: Ср(0) -> Вт(5) = 6 дней, потом новая Ср.
    # То есть период "недели" = 6 дней, начинающихся со СР и заканчивающихся ВТ.
    
    # Логика проверки: нам нужно определить, какая неделя "активна" прямо сейчас.
    # Если мы в Пн-Вт периода после среды, то активна неделя, которая началась со среды прошла недели.
    # Но проще: всегда вычисляем timestamps для недели, начинающейся со среды, 
    # и смотрим, где now находится.
    
    # Найдем ts последней среды (beginning of current potential week):
    # Среда этой недели = today - ((wd - 2) % 7 дней ... но смотря выше, %)
    # Используем другой метод: нашли dt с weekday=2 (среда) недели containing now.
    
    # Простой способ: вычтем дни, чтобы попасть в среду недели "текущей или прошедшей"
    delta_to_wed = (2 - wd) % 7  # дней до ближайшей среды вперед (или назад если отрицательно_mod?)
    # В Python % всегда неотрицательный: (2-3)%7 = 6. Но мы хотим -1 (на 1 день назад).
    # Вместо этого: если resultado % 7 дает 6, это значит "6 дней вперед", но от Чт до Ср 5 дней.
    # Let's just compute: days_since_wed = (wd - 2) % 7  # сколько дней прошло с последней среды
    # wd=0(Пн): (0-2)%7 = 5... прошло 5 дней с среды? Пн - это 5 дней после Ср предыдущей недели? 
    #   Ср прошлой недели -> Чт(1) -> Пт(2) -> Сб(3) -> Вс(4) -> Пн(5). Да, 5 дней прошло.
    # wd=1(Вт): (1-2)%7 = 6... прошло 6 дней: Ср->Чт->Пт->Сб->Вс->Пн->Вт. Да.
    # wd=2(Ср): (2-2)%7 = 0. 0 дней.
    # wd=3(Чт): (3-2)%7 = 1. 1 день прошло (вчера была Ср).
    # wd=4(Пт): (4-2)%7 = 2. 2 дня прошло.
    # wd=5(Сб): (5-2)%7 = 3. 3 дня прошло.
    # wd=6(Вс): (6-2)%7 = 4. 4 дня прошло.
    
    days_since_wed = (wd - 2) % 7  # 0..6, сколько дней прошло с последней среды
    
    # Теперь вычислим start of week (ts last wednesday)
    # last_wed_midnight = now_midnight - days_since_wed * 86400
    # Но проще: вычислим ts начала недели (среды) как now - days_since_wed * 86400 - (time_today_to_midnight)
    
    from datetime import datetime, timedelta
    now_dt = datetime.fromtimestamp(now)
    # Получаем дату "сегодня" в 00:00
    today_midnight = datetime(now_dt.year, now_dt.month, now_dt.day).timestamp()
    # last_wed_ts = today_midnight - days_since_wed * 86400
    # Но это даст us timestamp среды этой "цифровой недели", посчитанной от midnight today.
    # Если today Пн (wd=0), days_since_wed=5, last_wed_ts = today_midnight - 5*86400 = last Ср 00:00. ✓
    # Если today Чт (wd=3), days_since_wed=1, last_wed_ts = today_midnight - 1*86400 = вчера Ср 00:00. ✓
    
    last_wed_ts = int(today_midnight) - days_since_wed * 86400
    # last_wed_ts — это 00:00 среды, которая была (или сегодня, если today Ср).
    # Текущая неделя: [last_wed_ts, last_wed_ts + 6*86400) — 6 дней.
    week_start = last_wed_ts
    week_end = last_wed_ts + 6 * 86400  # вторник inclusive + 1sec, но для проверки достаточно
    
    # day_names для текущего отсчета: начиная с среды
    # days_from_wed = [0,1,2,3,4,5] -> [Ср, Чт, Пт, Сб, Вс, Пн]
    # а Вт - это последний день, week_end - 1 day
    day_names = ["ср", "чт", "пт", "сб", "вс", "пн"]
    
    return week_start, week_end, day_names


def is_within_current_week(target_date_str, week_start, week_end):
    """Проверяет, попадает ли target_date (строка ISO) в текущую неделю."""
    if not target_date_str:
        return False
    try:
        # Парсим дату вида "2026-01-07" или "2026-01-07 00:00:00"
        td = time.strptime(target_date_str, "%Y-%m-%d")
        target_ts = time.mktime(td)
        return week_start <= target_ts < week_end
    except ValueError:
        return False


def get_week_info(week_start, week_end, day_names):
    """Возвращает строковое описание недели."""
    from datetime import datetime
    start_dt = datetime.fromtimestamp(week_start)
    end_dt = datetime.fromtimestamp(week_end - 86400)  # вторник 23:59:59
    return f"{start_dt:%d.%m} — {end_dt:%d.%m} ({day_names[0]}—{day_names[-1]})"


# --- main server logic ---
class DashboardServer(ThreadingHTTPServer):
    def __init__(self, address, network, db_path):
        self.allowed_network = network
        self.allowed_host = f"{address[0]}:{address[1]}"
        self.db_path = db_path
        self.workers = BoundedSemaphore(16)
        super().__init__(address, DashboardHandler)


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # suppress logging

    def verify_request(self, request, client_address):
        return (
            ipaddress.IPv4Address(client_address[0]) in self.allowed_network
            and self.workers.acquire(blocking=False)
        )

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

    def do_GET(self):
        if not self.host_allowed():
            return
        try:
            parts = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        path = parts.path

        # --- API endpoints ---
        if path == "/api/items":
            self._api_items_get()
            return
        if path == "/api/week":
            self._api_week_get()
            return
        if path == "/api/status":
            self._api_status_get()
            return

        # --- route static from web/
        route = ROUTES.get(path)
        if route:
            name, content_type = route
            target = WEB / name
            if target.is_file():
                self.reply(HTTPStatus.OK, target.read_bytes(), content_type)
            else:
                self.reply(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return

        self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

    def host_allowed(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return False
        return True

    # --- API: /api/items ---
    def _api_items_get(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT id, item_name, quality, target_date, goal_name, status, priority FROM drops ORDER BY priority").fetchall()
        items = [dict(r) for r in rows]
        conn.close()
        self._json(200, items)

    def _api_items_post(self):
        # Parse body
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            self._json(400, {"error": "empty body"})
            return
        try:
            body = json.loads(self.rfile.read(content_length))
        except (json.JSONDecodeError, ValueError):
            self._json(400, {"error": "invalid json"})
            return

        item_name = (body.get("item_name") or "").strip()
        quality = (body.get("quality") or "").strip()
        target_date = (body.get("target_date") or "").strip()
        goal_name = (body.get("goal_name") or "").strip()
        priority = int(body.get("priority", 0))

        if not item_name:
            self._json(400, {"error": "item_name required"})
            return

        # Calculate week from target_date
        conn = sqlite3.connect(self.db_path)
        # Check if item with same name exists
        existing = conn.execute("SELECT id FROM drops WHERE item_name=?", (item_name,)).fetchone()

        if existing:
            # Update
            drop_id = existing[0]
            conn.execute(
                "UPDATE drops SET quality=?, target_date=?, goal_name=?, priority=?, updated_at=unixepoch WHERE id=?",
                (quality, target_date, goal_name, priority, drop_id),
            )
            message = "updated"
        else:
            # Insert new
            conn.execute(
                "INSERT INTO drops (item_name, quality, target_date, goal_name, priority, status) VALUES (?, ?, ?, ?, ?, 'active')",
                (item_name, quality, target_date, goal_name, priority),
            )
            drop_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            message = "added"

        conn.commit()
        conn.close()
        self._json(200, {"status": message, "id": drop_id})

    def _api_items_put(self, id_str):
        try:
            drop_id = int(id_str)
        except ValueError:
            self._json(400, {"error": "invalid id"})
            return

        conn = sqlite3.connect(self.db_path)
        row = conn.execute("SELECT id FROM drops WHERE=?", (drop_id,)).fetchone()
        if not row:
            self._json(404, {"error": "not found"})
            conn.close()
            return

        # Read current
        cur = conn.execute("SELECT item_name, quality, target_date, goal_name, priority, status FROM drops WHERE id=?", (drop_id,)).fetchone()
        
        # Parse path for new values? Actually PUT typically has body.
        # For simplicity, we'll accept query params or require body.
        # Let's implement minimal: we'll just allow status update via query? 
        # Actually, re-reading TZ: PUT /api/items/{id} should edit.
        # Let's keep it simple and accept body like POST but for specific id.
        
        # For now, let's just allow status change:
        # Actually, let's re-read the handler: we need to handle PUT differently.
        # BaseHTTPRequestHandler doesn't directly give us PUT body easily without parsing.
        # Let's do minimal: we'll support PUT with body json like POST.
        
        # Check if we already handled PUT in do_PUT... we don't have do_PUT yet.
        # Let's add do_PUT method below.
        conn.close()
        self._json(501, {"error": "not implemented yet"})
        return

    def _api_items_delete(self, id_str):
        try:
            drop_id = int(id_str)
        except ValueError:
            self._json(400, {"error": "invalid id"})
            return

        conn = sqlite3.connect(self.db_path)
        conn.execute("DELETE FROM drops WHERE id=?", (drop_id,))
        conn.commit()
        conn.close()
        self._json(200, {"status": "deleted"})

    # --- API: /api/week ---
    def _api_week_get(self):
        week_start, week_end, day_names = get_current_week()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        # Check progress
        prog = conn.execute("SELECT drop_completed, completed_at FROM weekly_progress WHERE id=1").fetchone()
        drop_completed = prog["drop_completed"] if prog else 0
        completed_at = prog["completed_at"] if prog else None

        # Items with target_date in current week
        items = conn.execute(
            "SELECT id, item_name, quality, target_date, goal_name, status FROM drops WHERE target_date IS NOT NULL AND status='active'"
        ).fetchall()
        items_in_week = []
        for r in items:
            target_ts = None
            if r["target_date"]:
                try:
                    td = time.strptime(r["target_date"], "%Y-%m-%d")
                    target_ts = time.mktime(td)
                except ValueError:
                    pass
            in_week = False
            if target_ts and week_start <= target_ts < week_end:
                in_week = True
            items_in_week.append({
                "id": r["id"],
                "item_name": r["item_name"],
                "quality": r["quality"],
                "target_date": r["target_date"],
                "goal_name": r["goal_name"],
                "in_current_week": in_week,
            })
        conn.close()

        # Days remaining calculation
        now = time.time()
        days_remaining = max(0, ((week_end - now) // 86400) + 1)  # days from today to week_end inclusive
        # But per TZ: week is 6 days Wed-Tue. If today is within that range, days_remaining = days from today to Tue inclusive.
        # Упростим: показываем сколько дней до конца недели (до вторника включительно).
        days_left = 0
        if week_start <= now < week_end:
            days_left = int((week_end - now) // 86400) + 1  # +1 потому что считаем сегодняшний день too? 
            # Actually, если now в среду, days_left should be 6 (ср-вт включительно).
            # Проверим: week_end - now = 6*86400 когда now = week_start (ср 00:00). 
            # (6*86400 // 86400) + 1 = 7. Но дней 6. Нужно без +1 или иначе.
            # Пересчитаем: если now = week_start (ср 00:00), до вторника 6 дней (ср, чт, пт, сб, вс, пн -> это 6 дней, Вт на следующий день).
            # Hmm, по ТЗ: "неделя начинается со среды по вторник, то есть 6 дней". 
            # Значит, дни: ср(1), чт(2), пт(3), сб(4), вс(5), пн(6) - и всё, вторник - это day 7 но NEW week starts.
            # Wait: "6 days" means count from wed to tue inclusive? Let's count: wed, thu, fri, sat, sun, mon = 6 days. Tue is the 7th day but new drop starts.
            # So the 6-day period is wed-mon. Tuesday is the separator.
            # Пересчет: если today Ср, days until "end of drop period" (до моника inclusive) = 5 days? 
            #   Ср->Чт(1), Пт(2), Сб(3), Вс(4), Пн(5). Вторник следующей недели начнется через 6 дней.
            #   Но по ТЗ: "на 7-ой уже новый дроп". То есть 7-й день вторник - новая неделя.
            #   Период, за который нужно фармить: 6 дней (ср-пон). А во вторник - новый дроп.
            #   Но напоминания должны приходить, пока не выбит дроп. Если дроп нужен к вторнику, то... 
            #   перечитаем ТЗ: "возможность указывать дату выпадения предмета, а также неделю, в которой она выпала, так как неделя начинается со среды по вторник, то есть 6 дней, так как на 7-ой уже новый дроп."
            #   То есть: Выпадает предмет в течение 6 дней (ср-пон). Во вторник новый дроп.
            #   Значит, нужно фармить в течение 6 дней (ср-пон). Во вторник - можно считать, что дроп выбит/недели завершена.
            #   Но пользователь может указывать target_date в любую среду-вторник.
            #   И напоминания должны приходить каждый день, пока не наступит вторник (конец недели).
            
            # Давайте проще: days_remaining = количество дней от сегодня до вторника включительно (но не более 6).
            # Если today Ср: до Вт включительно 6 дней (ср, чт, пт, сб, вс, пн). Вторник - new week.
            #   days_remaining = 6 (включая сегодня)
            # Сегодня Чт: days_remaining = 5 (чт, пт, сб, вс, пн) + 1? Или 5 дней осталось до понедельника?
            #   По ТЗ напоминания "ежедневные" до конца недели. Если начну с Чт, напоминания буд-т 5 дней (чт, пт, сб, вс, пн), а во вторник new week.
            #   Но возможно, system should send reminder "today is day X of the week".
            #   Для упрощения: days_remaining = number of days from today to Tuesday (not inclusive?), но bounded by 6.
            
            # Давайте расчет простой формулой:
            # diff_days = (week_end - now) // 86400  # сколько полных дней осталось
            # Но week_end = last_wed_ts + 6*86400. Если now = last_wed_ts (ср 00:00), diff_days = 6.
            # Если now = last_wed_ts + 5*86400 (пн 00:00), diff_days = 1 (осталось 1 полный день? пн+вет = вторник).
            #   Но на самом деле с понедельника по вторник - это 1 день, и дроп всё ещё "активен" в эту понедельник-день.
            #   По ТЗ: "так как на 7-ой уже новый дроп" - значит, пока не наступил вторник, дроп еще можно выбить.
            #   То есть в понедельник (день 6 цикла) дроп еще можно выбить.
            #   В понедельник 00:00 до вторника 00:00 - это 1 день. Но весь понедельник - 6-й день недели.
            
            # Логичнее считать days_remaining как количество дней от今天 (включительно) до понедельника включительно.
            # Или: days_remaining = min(6, max(0, 6 - days_since_week_start))
            # где days_since_week_start = (now - week_start) // 86400
        
        days_since_week_start = int((now - week_start) // 86400) if now >= week_start else 0
        days_remaining = max(0, 6 - days_since_week_start)  # дней осталось до конца периода фарма (вкл. пн)
        # Но если days_since_week_start >= 6, значит мы после среды-вторника периода, новая неделя.
        # В этом случае days_remaining = 0, и напоминания должны прекратиться (или начнется новая неделя).
        
        # Actually, if days_since_week_start >= 6, we are in Tue+ territory, new week started.
        # Let's cap at 0.
        if days_since_week_start >= 6:
            days_remaining = 0

        self._json(200, {
            "current_week": get_week_info(week_start, week_end, day_names),
            "drop_completed": bool(drop_completed),
            "items_in_week": items_in_week,
            "days_remaining": days_remaining,
            "reminder_active": not bool(drop_completed),  # напоминания активны, если дроп не выбит
        })

    # --- API: /api/status ---
    def _api_status_get(self):
        week_start, week_end, day_names = get_current_week()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT daily_reminder, reminder_time FROM user_prefs WHERE id=1").fetchone()
        prefs = dict(row) if row else {"daily_reminder": 1, "reminder_time": "09:00"}
        conn.close()
        items_count = 0
        # Quick count
        try:
            conn2 = sqlite3.connect(self.db_path)
            items_count = conn2.execute("SELECT COUNT(*) FROM drops").fetchone()[0]
            conn2.close()
        except:
            pass
        self._json(200, {
            "service": "steam-drop",
            "port": 8133,
            "status": "running",
            "current_week": get_week_info(week_start, week_end, day_names),
            "items_count": items_count,
            "reminders": {"enabled": bool(prefs.get("daily_reminder")), "time": prefs.get("reminder_time")},
        })

    # --- POST /api/reminders ---
    def do_POST(self):
        if not self.host_allowed():
            return
        try:
            parts = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        path = parts.path

        if path == "/api/reminders":
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length == 0:
                self._json(400, {"error": "empty body"})
                return
            try:
                body = json.loads(self.rfile.read(content_length))
            except (json.JSONDecodeError, ValueError):
                self._json(400, {"error": "invalid json"})
                return
            enabled = body.get("enabled", False)
            time_val = body.get("time", "09:00")
            # Save prefs
            conn = sqlite3.connect(self.db_path)
            conn.execute(
                "UPDATE user_prefs SET daily_reminder=?, reminder_time=? WHERE id=1",
                (1 if enabled else 0, time_val),
            )
            # Ensure row exists
            conn.execute(
                "INSERT OR IGNORE INTO user_prefs (daily_reminder, reminder_time) VALUES (1, '09:00')",
            )
            conn.commit()
            conn.close()
            self._json(200, {"status": "updated", "enabled": enabled, "time": time_val})
            return

        self._json({"ok": False, "error": "unknown"}, 404)

    # --- PUT /api/items/{id} ---
    def do_PUT(self):
        if not self.host_allowed():
            return
        try:
            parts = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        path = parts.path
        # /api/items/{id}
        m = re.match(r"/api/items/(\d+)$", path)
        if not m:
            self.reply(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return
        drop_id = m.group(1)

        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            self._json(400, {"error": "empty body"})
            return
        try:
            body = json.loads(self.rfile.read(content_length))
        except (json.JSONDecodeError, ValueError):
            self._json(400, {"error": "invalid json"})
            return

        conn = sqlite3.connect(self.db_path)
        # Read current
        cur = conn.execute("SELECT item_name, quality, target_date, goal_name, priority, status FROM drops WHERE id=?", (drop_id,)).fetchone()
        if not cur:
            conn.close()
            self._json(404, {"error": "not found"})
            return

        item_name = body.get("item_name", cur[0]) or cur[0]
        quality = body.get("quality", cur[1]) if cur[1] else (body.get("quality") or cur[1])
        target_date = body.get("target_date", cur[2]) if cur[2] else (body.get("target_date") or cur[2])
        goal_name = body.get("goal_name", cur[3]) or cur[3]
        priority = int(body.get("priority", cur[4]) if cur[4] is not None else 0)

        conn.execute(
            "UPDATE drops SET item_name=?, quality=?, target_date=?, goal_name=?, priority=?, updated_at=unixepoch WHERE id=?",
            (item_name, quality, target_date, goal_name, priority, drop_id),
        )
        conn.commit()
        conn.close()
        self._json(200, {"status": "updated"})

    # --- Reply helpers ---
    def _json(self, status, data, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.reply(status, body, "application/json; charset=utf-8", headers)

    def reply(self, status, body, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Steam Drop — недельный фарм скинов")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8133)
    parser.add_argument("--network", default="127.0.0.0/8")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()

    network = ipaddress.IPv4Network(args.network, strict=False)

    with DashboardServer((str(args.bind), args.port), network, args.db) as server:
        print(f"Steam Drop listening on http://{server.allowed_host}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()