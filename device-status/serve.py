import argparse
import http.client
import ipaddress
import json
import ssl
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))

import market


WEB = Path(__file__).resolve().with_name("web")
ROUTES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/services": ("services.html", "text/html; charset=utf-8"),
    "/overview": ("overview.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/services.js": ("services.js", "text/javascript; charset=utf-8"),
    "/overview.js": ("overview.js", "text/javascript; charset=utf-8"),
    "/leaflet.js": ("leaflet.js", "text/javascript; charset=utf-8"),
    "/leaflet.css": ("leaflet.css", "text/css; charset=utf-8"),
    "/overview.css": ("overview.css", "text/css; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/theme.css": ("theme.css", "text/css; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/logo.png": ("logo.png", "image/png"),
}
SERVICES = (
    ("Nextcloud", "http://192.168.0.122:8080/"),
    ("AdGuard Home", "http://192.168.0.122:3080/"),
    ("Snowball", "https://192.168.0.122:8443/"),
    ("Local TikTok", "http://192.168.0.122:8126/"),
    ("local-happ", "http://192.168.0.122:8130/"),
    ("telegram-notify", "http://192.168.0.122:8131/"),
    ("linkstash", "http://192.168.0.122:8132/"),
    ("Steam Drop", "http://192.168.0.122:8133/"),
)
SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
TILE_CACHE = {}


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check_service(url):
    parts = urlsplit(url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = parts.path or "/"
    start = time.monotonic()
    connection = None
    try:
        if parts.scheme == "https":
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            connection = http.client.HTTPSConnection(host, port, timeout=3, context=context)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=3)
        connection.request("GET", path)
        response = connection.getresponse()
        response.read(64)
        return 200 <= response.status < 500, int((time.monotonic() - start) * 1000)
    except (OSError, http.client.HTTPException):
        return False, None
    finally:
        if connection is not None:
            connection.close()


def health_report():
    return [
        {"name": name, "ok": ok, "latency": latency}
        for name, url in SERVICES
        for ok, latency in (check_service(url),)
    ]


def control(path, payload=None):
    connection = http.client.HTTPConnection("127.0.0.1", 8125, timeout=4)
    try:
        if payload is None:
            connection.request("GET", path)
        else:
            connection.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = connection.getresponse()
        return json.loads(response.read())
    finally:
        connection.close()


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, address, network, snapshot):
        self.allowed_network = network
        self.allowed_host = f"{address[0]}:{address[1]}"
        self.snapshot = snapshot
        self.workers = BoundedSemaphore(16)
        super().__init__(address, DashboardHandler)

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


class DashboardHandler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        pass

    def do_GET(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return

        try:
            parts = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid request", "text/plain")
            return
        path = parts.path

        if path == "/api/services":
            try:
                body = json.dumps(control("/status")).encode()
            except (OSError, ValueError):
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, body, "application/json; charset=utf-8")
            return

        if path == "/api/health":
            body = json.dumps(health_report()).encode()
            self.reply(HTTPStatus.OK, body, "application/json; charset=utf-8")
            return

        if path == "/api/status":
            try:
                body = self.server.snapshot.read_bytes()
            except OSError:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, body, "application/json")
            return

        if path == "/api/market":
            try:
                body = json.dumps(market.market()).encode()
            except Exception:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, body, "application/json; charset=utf-8")
            return

        if path == "/api/weather":
            try:
                args = parse_qs(parts.query, max_num_fields=3)
                latitude = _number(args.get("lat", [""])[0])
                longitude = _number(args.get("lon", [""])[0])
                if latitude is not None and longitude is not None:
                    label = (args.get("label", [""])[0] or "").strip()
                    body = json.dumps(market.weather_point(latitude, longitude, label)).encode()
                else:
                    city = (args.get("city", [""])[0] or "").strip() or market.DEFAULT_CITY
                    body = json.dumps(market.weather(city)).encode()
            except Exception:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, body, "application/json; charset=utf-8")
            return

        if path == "/api/geocode":
            try:
                args = parse_qs(parts.query, max_num_fields=2)
                query = (args.get("q", [""])[0] or "").strip()
                if not query:
                    raise ValueError
                results = market.search(query)
            except Exception:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, json.dumps(results, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            return

        if path == "/api/reverse":
            try:
                args = parse_qs(parts.query, max_num_fields=2)
                latitude = _number(args.get("lat", [""])[0])
                longitude = _number(args.get("lon", [""])[0])
                if latitude is None or longitude is None:
                    raise ValueError
                label = market.reverse(latitude, longitude)
            except Exception:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(HTTPStatus.OK, json.dumps({"label": label}).encode(), "application/json; charset=utf-8")
            return

        if path.startswith("/api/tiles/"):
            parts_tile = path[len("/api/tiles/"):].split("/")
            if len(parts_tile) != 3:
                self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
                return
            z, x, y = parts_tile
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
                data, content_type = market.tile(z, x, y)
            except Exception:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"", "image/png")
                return
            if len(TILE_CACHE) > 400:
                TILE_CACHE.clear()
            TILE_CACHE[(z, x, y)] = data
            self.reply(HTTPStatus.OK, data, content_type or "image/png")
            return

        if path == "/api/openrouter":
            self.connection.settimeout(30)
            authorization = self.headers.get("Authorization")
            if not authorization or not authorization.startswith("Bearer "):
                self.reply(HTTPStatus.UNAUTHORIZED, b"{}", "application/json")
                return
            try:
                context = ssl.create_default_context()
                request = Request(
                    "https://openrouter.ai/api/v1/auth/key",
                    headers={
                        "Authorization": authorization,
                        "User-Agent": "Snowball/1.0",
                        "Accept": "application/json",
                    },
                )
                with urlopen(request, timeout=8, context=context) as response:
                    data = json.loads(response.read().decode("utf-8")).get("data", {})
                credits = {}
                try:
                    credit_request = Request(
                        "https://openrouter.ai/api/v1/credits",
                        headers={"Authorization": authorization, "User-Agent": "Snowball/1.0"},
                    )
                    with urlopen(credit_request, timeout=8, context=context) as response:
                        credits = json.loads(response.read().decode("utf-8")).get("data", {})
                except (HTTPError, URLError, OSError, ValueError):
                    credits = {}
            except (HTTPError, URLError, OSError, ValueError):
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            payload = {
                "free": data.get("free_model_daily_requests"),
                "credits": credits,
                "is_free_tier": data.get("is_free_tier"),
            }
            self.reply(HTTPStatus.OK, json.dumps(payload).encode(), "application/json; charset=utf-8")
            return

        if path == "/api/portfolio":
            try:
                connection = http.client.HTTPConnection("127.0.0.1", 8124, timeout=6)
                try:
                    cookie = self.headers.get("Cookie")
                    headers = {"Cookie": cookie} if cookie else {}
                    connection.request("GET", "/api/portfolio?account=all&days=30", headers=headers)
                    response = connection.getresponse()
                    body = response.read()
                    status = response.status
                finally:
                    connection.close()
            except (OSError, http.client.HTTPException):
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
                return
            self.reply(status, body, "application/json; charset=utf-8")
            return

        route = ROUTES.get(path)
        if route is None:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return

        name, content_type = route
        self.reply(HTTPStatus.OK, (WEB / name).read_bytes(), content_type)

    def do_POST(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return
        if self.path != "/api/services/toggle":
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            name = data.get("name")
            action = data.get("action")
            if name not in ("nextcloud", "adguard") or action not in ("start", "stop"):
                raise ValueError
            body = json.dumps(control("/toggle", {"name": name, "action": action})).encode()
        except (ValueError, OSError):
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"{}", "application/json")
            return
        self.reply(HTTPStatus.OK, body, "application/json; charset=utf-8")

    def reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", SECURITY_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Показать метрики сервера в браузере")
    parser.add_argument("--bind", type=ipaddress.IPv4Address, default="127.0.0.1")
    parser.add_argument("--network", type=ipaddress.IPv4Network, default="127.0.0.0/8")
    parser.add_argument("--port", type=int, default=8123)
    parser.add_argument("--snapshot", type=Path, default=Path("/run/device-status/status.json"))
    args = parser.parse_args()

    with DashboardServer((str(args.bind), args.port), args.network, args.snapshot) as server:
        print(f"http://{args.bind}:{args.port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
