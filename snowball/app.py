import argparse
import json
import os
import re
import signal
import sqlite3
import time
from datetime import datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import InvalidToken

from access import COOKIE, OWNER, TOKEN, Access, ActionError, cookie
from analytics import History, ZONE
from broker import BrokerError, LogoUnavailable, TBank
from market import DEFAULT_CITY
from market import market as market_report
from market import reverse as reverse_report
from market import tile as tile_report
from market import weather as weather_report
from market import weather_point as weather_point_report
from market import _number
from report import build as build_weekly, send as send_weekly, next_weekly_run
from storage import INTERVAL, Store


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/theme.css": ("theme.css", "text/css; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/logo.png": ("logo.png", "image/png"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/analytics": ("analytics.html", "text/html; charset=utf-8"),
    "/analytics.js": ("analytics.js", "text/javascript; charset=utf-8"),
    "/login": ("login.html", "text/html; charset=utf-8"),
    "/login.js": ("login.js", "text/javascript; charset=utf-8"),
    "/settings": ("settings.html", "text/html; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/settings-page.js": ("settings-page.js", "text/javascript; charset=utf-8"),
    "/calculator": ("calculator.html", "text/html; charset=utf-8"),
    "/calculator.js": ("calculator.js", "text/javascript; charset=utf-8"),
}
ANALYTICS_VIEWS = {
    "/api/operations": "operations", "/api/income": "income",
    "/api/performance": "performance", "/api/structure": "structure",
}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
TILE_CACHE = {}


def collect(store, broker):
    accounts = broker.accounts()
    if not accounts:
        return "no_accounts"
    requested = {}
    failures = []
    successes = 0
    for account in accounts:
        identifier, name = account.identifier, account.name
        try:
            portfolio = broker.portfolio(identifier)
        except BrokerError as error:
            failures.append(error.state)
            store.account_result(identifier, name, int(time.time()), error=error.state)
            continue
        store.account_result(identifier, name, int(time.time()), portfolio=portfolio)
        successes += 1
        for item in portfolio["positions"]:
            if item["instrument"]:
                requested[item["instrument"]] = item["instrument_type"]
    if not successes:
        return failures[0]
    cached = store.metadata()
    checked_logos = store.checked_logos()
    # Leave room for other clients within the bank's instrument-service limit.
    missing = [key for key in requested if key not in cached or key not in checked_logos][:100]
    entries = []
    logos = []
    downloaded = {}
    cdn_available = True
    for key in missing:
        try:
            ticker, name, filename = broker.instrument(key, requested[key])
        except BrokerError as error:
            if error.status in (400, 404):
                entries.append((key, *cached.get(key, ("", ""))))
                logos.append((key, None))
                continue
            break
        old_ticker, old_name = cached.get(key, ("", ""))
        entries.append((key, ticker or old_ticker, name or old_name))
        if filename and filename not in downloaded and cdn_available:
            try:
                downloaded[filename] = broker.logo(filename)
            except LogoUnavailable:
                cdn_available = False
        if not filename or filename in downloaded:
            logos.append((key, downloaded.get(filename)))
    if entries or logos:
        store.save_metadata(entries, logos)
    return "partial" if failures else "ready"


def read_legacy_token(token_path):
    try:
        return token_path.read_text(encoding="ascii").strip() if token_path else ""
    except (OSError, UnicodeError):
        return None


class Portfolios:
    def __init__(self, db, access, legacy_token, ca_path):
        self.db = db
        self.access = access
        self.legacy_token = legacy_token
        self.ca_path = ca_path
        self.stores = {OWNER: Store(db)}
        self.lock = Lock()
        self.wake = Event()
        self.analytics_wake = Event()

    def store(self, user_id):
        with self.lock:
            if user_id not in self.stores:
                path = self.db.parent / "users" / user_id / "portfolio.sqlite3"
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                store = Store(path)
                if store.dashboard(None, 7)["sync"]["state"] == "starting":
                    store.sync("needs_token")
                self.stores[user_id] = store
            return self.stores[user_id]

    def collect_one(self, user_id, encrypted):
        if encrypted is None and not self.legacy_token:
            return "invalid_token_file" if self.legacy_token is None else "needs_token"
        try:
            token = self.access.cipher.decrypt(encrypted).decode("ascii") if encrypted else self.legacy_token
            broker = TBank(token, self.ca_path)
            return collect(self.store(user_id), broker)
        except BrokerError as error:
            return error.state
        except InvalidToken:
            return "invalid_token_file"
        except OSError:
            return "tls_error"
        except (sqlite3.Error, TypeError, KeyError, ValueError, AttributeError) as error:
            print(f"Collection failed: {type(error).__name__}", flush=True)
            return "internal_error"

    def sources(self):
        return {OWNER: None, **(self.access.broker_sources() if self.access else {})}

    def run_analytics(self, stop):
        due = {}
        while not stop.is_set():
            self.analytics_wake.clear()
            try:
                for user_id, encrypted in self.sources().items():
                    if stop.is_set():
                        return
                    previous, next_run = due.get(user_id, (None, 0))
                    if previous == encrypted and time.monotonic() < next_run:
                        continue
                    retry = False
                    try:
                        token = self.access.cipher.decrypt(encrypted).decode("ascii") if encrypted else self.legacy_token
                        if token:
                            broker = TBank(token, self.ca_path)
                            history = History(self.store(user_id))
                            now = int(time.time())
                            for account in broker.accounts():
                                if stop.is_set():
                                    return
                                retry = history.sync_account(broker, account, now) or retry
                            retry = history.sync_payouts(broker, now) or retry
                    except (BrokerError, InvalidToken, OSError, ValueError, TypeError, KeyError) as error:
                        print(f"Analytics collection failed: {type(error).__name__}", flush=True)
                    due[user_id] = (encrypted, time.monotonic() + (60 if retry else INTERVAL))
            except sqlite3.Error as error:
                print(f"Analytics scheduler failed: {type(error).__name__}", flush=True)
            self.analytics_wake.wait(10)

    def run_weekly(self, stop):
        while not stop.is_set():
            now = datetime.now(ZONE)
            target = next_weekly_run(now)
            if stop.wait(max(1.0, (target - now).total_seconds())):
                return
            try:
                text = build_weekly(self.store(OWNER))
                if text:
                    result = send_weekly(text)
                    print(f"Weekly report: ok={bool(result.get('ok'))}", flush=True)
            except Exception as error:
                print(f"Weekly report failed: {type(error).__name__}", flush=True)

    def run(self, stop):
        due = {}
        while not stop.is_set():
            self.wake.clear()
            try:
                for user_id, encrypted in self.sources().items():
                    if stop.is_set():
                        return
                    previous, next_run = due.get(user_id, (None, 0))
                    if previous == encrypted and time.monotonic() < next_run:
                        continue
                    state = self.collect_one(user_id, encrypted)
                    if self.sources().get(user_id) == encrypted:
                        self.store(user_id).sync(state)
                    due[user_id] = (encrypted, time.monotonic() + INTERVAL)
            except sqlite3.Error as error:
                print(f"Collection scheduler failed: {type(error).__name__}", flush=True)
            self.wake.wait(10)


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, port, store, access=None, portfolios=None):
        self.store = store
        self.access = access
        self.portfolios = portfolios
        self.workers = BoundedSemaphore(12)
        self.assets = {
            route: ((ROOT / "web" / file).read_bytes(), content_type)
            for route, (file, content_type) in ASSETS.items()
        }
        super().__init__(("127.0.0.1", port), Handler)
        self.allowed_host = f"127.0.0.1:{self.server_port}"

    def verify_request(self, request, client_address):
        return self.workers.acquire(blocking=False)

    def process_request(self, request, client_address):
        try:
            request.settimeout(20)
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
    def log_request(self, code="-", size="-"):
        pass

    def host_allowed(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return False
        return True

    def session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        entry = cookies.get(COOKIE)
        return entry.value if entry and TOKEN.fullmatch(entry.value) else None

    def do_GET(self):
        if not self.host_allowed():
            return
        try:
            url = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        access = self.server.access
        user = access.user(self.session_token()) if access else None
        if url.path in {"/", "/analytics", "/settings", "/calculator"} and access and not user:
            self.reply(HTTPStatus.SEE_OTHER, b"", "text/plain", {"Location": "/login"})
            return
        if url.path == "/api/summary":
            if self.client_address[0] != "127.0.0.1":
                self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
                return
            store = self.server.portfolios.store(OWNER)
            try:
                data = store.dashboard("all", 1)
            except sqlite3.Error:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(
                HTTPStatus.OK, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8",
            )
            return
        if url.path == "/api/session" and access:
            if user:
                connected = bool(user[2] or (user[0] == OWNER and self.server.portfolios.legacy_token))
                self.json_reply(HTTPStatus.OK, {"name": user[1], "connected": connected})
            else:
                self.json_reply(HTTPStatus.OK, {"setup": access.setup_pending()})
            return
        if url.path == "/api/portfolio" or url.path in ANALYTICS_VIEWS:
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            elif access and not user:
                self.json_reply(HTTPStatus.UNAUTHORIZED, {"error": "Войди в Snowball."})
            else:
                store = self.server.portfolios.store(user[0]) if access else self.server.store
                if url.path == "/api/portfolio":
                    self.dashboard(store, url.query)
                else:
                    self.analytics(store, ANALYTICS_VIEWS[url.path], url.query)
        elif url.path in self.server.assets and not url.query:
            body, content_type = self.server.assets[url.path]
            self.reply(HTTPStatus.OK, body, content_type)
        elif url.path == "/api/market":
            if access and not user:
                self.json_reply(HTTPStatus.UNAUTHORIZED, {"error": "Войди в Snowball."})
            else:
                self.json_reply(HTTPStatus.OK, market_report())
        elif url.path == "/api/weather":
            if access and not user:
                self.json_reply(HTTPStatus.UNAUTHORIZED, {"error": "Войди в Snowball."})
            else:
                self.weather(user, url.query)
        elif url.path == "/api/reverse":
            if access and not user:
                self.json_reply(HTTPStatus.UNAUTHORIZED, {"error": "Войди в Snowball."})
            else:
                self.reverse(url.query)
        elif url.path.startswith("/api/tiles/"):
            if access and not user:
                self.json_reply(HTTPStatus.UNAUTHORIZED, {"error": "Войди в Snowball."})
            else:
                self.tile(url.path)
        else:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

    def do_POST(self):
        if not self.host_allowed():
            return
        access = self.server.access
        if not access or self.path not in {"/api/login", "/api/register", "/api/setup", "/api/logout", "/api/token", "/api/weather"}:
            self.json_reply(HTTPStatus.NOT_FOUND, {"error": "Страница не найдена."})
            return
        if self.headers.get("Origin") not in access.origins:
            self.json_reply(HTTPStatus.FORBIDDEN, {"error": "Недопустимый источник запроса."})
            return
        try:
            payload = self.read_json()
            previous = self.session_token()
            if self.path == "/api/logout":
                access.logout(previous)
                self.json_reply(HTTPStatus.OK, {}, {"Set-Cookie": cookie("", 0)})
            elif self.path == "/api/token":
                user = access.user(previous)
                if not user:
                    raise ActionError("Войди в Snowball.", HTTPStatus.UNAUTHORIZED)
                access.throttle("token", user[0], 5, 60)
                self.connect_broker(user[0], self.field(payload, "token"))
                self.json_reply(HTTPStatus.OK, {})
            elif self.path == "/api/weather":
                user = access.user(previous)
                if not user:
                    raise ActionError("Войди в Snowball.", HTTPStatus.UNAUTHORIZED)
                access.throttle("weather", user[0], 30, 60)
                latitude = payload.get("lat")
                longitude = payload.get("lon")
                if latitude is not None and longitude is not None:
                    latitude = _number(latitude)
                    longitude = _number(longitude)
                    if latitude is None or longitude is None or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                        raise ActionError("Проверь координаты.")
                    label = payload.get("label")
                    label = label.strip() if isinstance(label, str) else ""
                    if len(label) > 120:
                        raise ActionError("Слишком длинное название.")
                    self.server.portfolios.store(user[0]).set_weather_location(
                        user[0], {"lat": latitude, "lon": longitude, "label": label}
                    )
                else:
                    city = self.field(payload, "city").strip()
                    if not 1 <= len(city) <= 80:
                        raise ActionError("Укажи населённый пункт.")
                    self.server.portfolios.store(user[0]).set_weather_location(user[0], {"label": city})
                self.json_reply(HTTPStatus.OK, {})
            else:
                source = self.headers.get("X-Snowball-Client-IP", self.client_address[0])
                access.throttle("login", source, 15, 300)
                name = self.field(payload, "name").strip()
                password = self.field(payload, "password")
                if self.path == "/api/login":
                    user_id = access.authenticate(name, password)
                else:
                    code = self.field(payload, "code").strip() if self.path == "/api/setup" else None
                    user_id = access.register(name, password, code)
                token = access.create_session(user_id, previous)
                self.json_reply(HTTPStatus.OK, {}, {"Set-Cookie": cookie(token)})
        except ActionError as error:
            self.json_reply(error.status, {"error": str(error)})
        except sqlite3.Error:
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Хранилище временно недоступно."})

    def read_json(self):
        try:
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError
            size = int(lengths[0])
            if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, OSError, RecursionError) as error:
            raise ActionError("Не удалось прочитать запрос.") from error

    @staticmethod
    def field(payload, name):
        value = payload.get(name)
        if not isinstance(value, str):
            raise ActionError("Заполни все поля.")
        try:
            value.encode("utf-8")
        except UnicodeError as error:
            raise ActionError("Поле содержит недопустимые символы.") from error
        return value

    def connect_broker(self, user_id, token):
        token = token.strip()
        if not re.fullmatch(r"[!-~]{1,4096}", token):
            raise ActionError("Проверь формат токена Т‑Инвестиций.")
        portfolios = self.server.portfolios
        try:
            accounts = TBank(token, portfolios.ca_path).accounts()
        except BrokerError as error:
            messages = {
                "authentication_failed": "Т‑Инвестиции отклонили токен.",
                "read_only_required": "Выбери токен с правами «Только чтение».",
            }
            if error.state in messages:
                raise ActionError(messages[error.state]) from error
            raise ActionError("Т‑Инвестиции сейчас недоступны.", HTTPStatus.SERVICE_UNAVAILABLE) from error
        except OSError as error:
            raise ActionError("Т‑Инвестиции сейчас недоступны.", HTTPStatus.SERVICE_UNAVAILABLE) from error
        if not accounts:
            raise ActionError("У токена нет доступа к открытым счетам.")
        self.server.access.set_broker_token(user_id, token)
        portfolios.wake.set()
        portfolios.analytics_wake.set()

    def analytics(self, store, view, query):
        try:
            args = parse_qs(query, max_num_fields=3)
            account = int(args["account"][0]) if "account" in args else None
            days = int(args.get("days", ["30"])[0])
            page = int(args.get("page", ["1"])[0])
            if days not in (0, 7, 30, 90, 365) or not 1 <= page <= 1_000_000:
                raise ValueError("Invalid request")
            self.json_reply(HTTPStatus.OK, History(store).read(view, account, days, page))
        except (OverflowError, ValueError):
            self.json_reply(HTTPStatus.BAD_REQUEST, {"error": "Проверь счёт, период и номер страницы."})
        except sqlite3.Error:
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Аналитика временно недоступна."})

    def weather(self, user, query=""):
        store = self.server.portfolios.store(user[0]) if self.server.access else self.server.store
        saved = store.weather_location(user[0]) if self.server.access else None
        try:
            args = parse_qs(query, max_num_fields=3)
            latitude = _number(args.get("lat", [""])[0])
            longitude = _number(args.get("lon", [""])[0])
            if latitude is not None and longitude is not None:
                label = (args.get("label", [""])[0] or "").strip()
                report = weather_point_report(latitude, longitude, label)
            elif saved and saved.get("lat") is not None:
                report = weather_point_report(saved["lat"], saved["lon"], saved.get("label"))
            else:
                report = weather_report(saved.get("label") if saved else None or DEFAULT_CITY)
        except (URLError, OSError, ValueError, HTTPError):
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Погода временно недоступна."})
            return
        report["saved"] = saved
        self.json_reply(HTTPStatus.OK, report)

    def reverse(self, query):
        try:
            args = parse_qs(query, max_num_fields=2)
            latitude = _number(args.get("lat", [""])[0])
            longitude = _number(args.get("lon", [""])[0])
            if latitude is None or longitude is None:
                raise ValueError
            label = reverse_report(latitude, longitude)
        except (URLError, OSError, ValueError, HTTPError):
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Геокодинг временно недоступен."})
            return
        self.json_reply(HTTPStatus.OK, {"label": label})

    def tile(self, path):
        parts = path[len("/api/tiles/"):].split("/")
        if len(parts) != 3:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        z, x, y = parts
        if y.endswith(".png"):
            y = y[:-4]
        if not (z.isdigit() and x.isdigit() and y.isdigit()):
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        z, x, y = int(z), int(x), int(y)
        if z > 19 or x < 0 or y < 0 or x >= 2 ** z or y >= 2 ** z:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        cached = TILE_CACHE.get((z, x, y))
        if cached is not None:
            self.reply(HTTPStatus.OK, cached, "image/png")
            return
        try:
            data, content_type = tile_report(z, x, y)
        except (URLError, OSError, HTTPError):
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"", "image/png")
            return
        if len(TILE_CACHE) > 400:
            TILE_CACHE.clear()
        TILE_CACHE[(z, x, y)] = data
        self.reply(HTTPStatus.OK, data, content_type or "image/png")

    def dashboard(self, store, query):
        try:
            args = parse_qs(query, max_num_fields=4)
            raw_account = args["account"][0] if "account" in args else None
            account = "all" if raw_account == "all" else (int(raw_account) if raw_account is not None else None)
            days = int(args.get("days", ["30"])[0])
            if days not in (1, 7, 30, 90):
                raise ValueError("Invalid history range")
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid query", "text/plain")
            return
        try:
            data = store.dashboard(account, days)
        except sqlite3.Error:
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
            return
        self.reply(
            HTTPStatus.OK, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8",
        )

    def json_reply(self, status, data, headers=None):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", headers)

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
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Снимки портфеля Т‑Инвестиций")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8124)
    parser.add_argument("--ca", type=Path, default=ROOT / "tbank-ca.pem")
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--origin")
    args = parser.parse_args()
    os.umask(0o077)
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    token_file = args.token_file
    if token_file is None and credential_dir:
        token_file = Path(credential_dir) / "tbank.token"
    access = None
    if args.origin:
        if not credential_dir:
            parser.error("--origin requires the auth.key and owner.setup systemd credentials")
        credentials = Path(credential_dir)
        access = Access(
            args.db.with_name("access.sqlite3"), (credentials / "auth.key").read_bytes().strip(),
            (credentials / "owner.setup").read_bytes().strip(), args.origin,
        )
    portfolios = Portfolios(args.db, access, read_legacy_token(token_file), args.ca)
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    with DashboardServer(args.port, portfolios.store(OWNER), access, portfolios) as server:
        server.timeout = 0.5
        worker = Thread(target=portfolios.run, args=(stop,), daemon=True)
        analytics_worker = Thread(target=portfolios.run_analytics, args=(stop,), daemon=True)
        weekly_worker = Thread(target=portfolios.run_weekly, args=(stop,), daemon=True)
        worker.start()
        analytics_worker.start()
        weekly_worker.start()
        print(f"Listening on http://{server.allowed_host}/", flush=True)
        try:
            while not stop.is_set():
                server.handle_request()
        finally:
            stop.set()
            portfolios.wake.set()
            portfolios.analytics_wake.set()
            worker.join(timeout=2)
            analytics_worker.join(timeout=2)
            weekly_worker.join(timeout=2)


if __name__ == "__main__":
    main()
