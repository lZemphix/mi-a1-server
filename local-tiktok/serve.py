import argparse
import json
import os
import re
import sqlite3
import subprocess
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qs, quote, unquote, urlsplit


ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB_PATH = Path(os.environ.get("LOCAL_TIKTOK_DB", "/var/lib/local-tiktok/db.sqlite3"))
DEFAULT_STORAGE = "/run/media/greetd/sdcard/tiktok"
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; media-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=4)
    conn.isolation_level = None
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS videos ("
        "id INTEGER PRIMARY KEY, filename TEXT NOT NULL, path TEXT NOT NULL, "
        "author TEXT, hashtags TEXT, description TEXT, created INTEGER, favorite INTEGER DEFAULT 0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)"
    )
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def storage_dir(conn):
    path = Path(get_setting(conn, "storage", DEFAULT_STORAGE))
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = DB_PATH.parent / "videos"
        path.mkdir(parents=True, exist_ok=True)
        set_setting(conn, "storage", str(path))
    return path


def is_tiktok(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "tiktok.com" or host.endswith(".tiktok.com")


def import_video(url):
    conn = db()
    try:
        directory = storage_dir(conn)
        result = subprocess.run(
            [
                "yt-dlp", "--no-playlist", "--no-progress", "--quiet",
                "-f", "mp4/best", "-o", str(directory / "%(id)s.%(ext)s"),
                "--print-json", url,
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            timeout=110,
        )
        info = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        conn.close()
    conn = db()
    try:
        video_id = info.get("id")
        ext = info.get("ext") or "mp4"
        path = directory / f"{video_id}.{ext}"
        author = info.get("uploader") or info.get("channel") or ""
        tags = info.get("tags") or []
        hashtags = " ".join(f"#{tag}" for tag in tags)
        description = (info.get("title") or info.get("description") or "").strip()
        cur = conn.execute(
            "INSERT INTO videos (filename, path, author, hashtags, description, created) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (path.name, str(path), author, hashtags, description, int(time.time())),
        )
        return {"id": cur.lastrowid}
    except OSError:
        return None
    finally:
        conn.close()


def video_row(conn, video_id):
    return conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()


class Server(ThreadingHTTPServer):
    def __init__(self, address, network):
        self.allowed_network = network
        self.allowed_host = f"{address[0]}:{address[1]}"
        self.workers = BoundedSemaphore(16)
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        import ipaddress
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


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        pass

    def host_allowed(self):
        if self.headers.get_all("Host") != [self.server.allowed_host]:
            self.reply(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
            return False
        return True

    def do_GET(self):
        if not self.host_allowed():
            return
        try:
            parts = urlsplit(self.path)
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Invalid", "text/plain")
            return
        path = parts.path
        conn = db()
        try:
            if path == "/api/videos":
                rows = conn.execute(
                    "SELECT id, filename, author, hashtags, description, created, favorite "
                    "FROM videos ORDER BY created DESC"
                ).fetchall()
                self.json(HTTPStatus.OK, [dict(r) for r in rows])
                return
            if path.startswith("/api/video/"):
                self.stream(conn, path)
                return
            if path == "/api/settings":
                self.json(HTTPStatus.OK, {"storage": get_setting(conn, "storage", DEFAULT_STORAGE)})
                return
            if path in ("/", "/upload"):
                name = "index.html" if path == "/" else "upload.html"
                self.reply(HTTPStatus.OK, (WEB / name).read_bytes(), TYPES[".html"])
                return
            route = {
                "/style.css": ("style.css", TYPES[".css"]),
                "/theme.css": ("theme.css", TYPES[".css"]),
                "/theme.js": ("theme.js", TYPES[".js"]),
                "/app.js": ("app.js", TYPES[".js"]),
                "/upload.js": ("upload.js", TYPES[".js"]),
            }.get(path)
            if route:
                self.reply(HTTPStatus.OK, (WEB / route[0]).read_bytes(), route[1])
                return
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
        finally:
            conn.close()

    def do_PUT(self):
        if not self.host_allowed():
            return
        parts = urlsplit(self.path)
        if parts.path != "/api/upload":
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        args = parse_qs(parts.query, max_num_fields=4)
        author = (args.get("author", [""])[0] or "").strip()[:120]
        hashtags = (args.get("hashtags", [""])[0] or "").strip()[:300]
        description = (args.get("description", [""])[0] or "").strip()[:500]
        filename = SAFE_NAME.sub("_", (args.get("filename", [""])[0] or "video.mp4"))[:120] or "video.mp4"
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= 2_000_000_000:
            self.reply(HTTPStatus.BAD_REQUEST, b"Bad length", "text/plain")
            return
        conn = db()
        try:
            directory = storage_dir(conn)
            dest = directory / filename
            base = dest
            counter = 1
            while dest.exists():
                dest = directory / f"{base.stem}-{counter}{base.suffix}"
                counter += 1
            remaining = length
            with open(dest, "wb") as out:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                dest.unlink(missing_ok=True)
                self.reply(HTTPStatus.BAD_REQUEST, b"Truncated", "text/plain")
                return
            cur = conn.execute(
                "INSERT INTO videos (filename, path, author, hashtags, description, created) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (dest.name, str(dest), author, hashtags, description, int(time.time())),
            )
            self.json(HTTPStatus.OK, {"id": cur.lastrowid})
        except OSError:
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"Storage error", "text/plain")
        finally:
            conn.close()

    def do_POST(self):
        if not self.host_allowed():
            return
        parts = urlsplit(self.path)
        if parts.path == "/api/import":
            self.connection.settimeout(120)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                url = data.get("url")
                if not isinstance(url, str) or not is_tiktok(url):
                    raise ValueError
            except (ValueError, OSError):
                self.reply(HTTPStatus.BAD_REQUEST, b"Bad request", "text/plain")
                return
            result = import_video(url)
            if result is None:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"Import failed", "text/plain")
                return
            self.json(HTTPStatus.OK, result)
            return
        if parts.path.startswith("/api/favorite/"):
            try:
                video_id = int(parts.path.rsplit("/", 1)[1])
            except ValueError:
                self.reply(HTTPStatus.BAD_REQUEST, b"Bad id", "text/plain")
                return
            conn = db()
            try:
                row = video_row(conn, video_id)
                if row is None:
                    self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
                    return
                conn.execute(
                    "UPDATE videos SET favorite=? WHERE id=?",
                    (0 if row["favorite"] else 1, video_id),
                )
                self.json(HTTPStatus.OK, {"favorite": 0 if row["favorite"] else 1})
            finally:
                conn.close()
            return
        if parts.path == "/api/settings":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                storage = data.get("storage")
                if not isinstance(storage, str) or not 1 <= len(storage) <= 300:
                    raise ValueError
            except (ValueError, OSError):
                self.reply(HTTPStatus.BAD_REQUEST, b"Bad request", "text/plain")
                return
            conn = db()
            try:
                set_setting(conn, "storage", storage)
                self.json(HTTPStatus.OK, {"storage": storage})
            finally:
                conn.close()
            return
        self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

    def stream(self, conn, path):
        try:
            video_id = int(path.rsplit("/", 1)[1])
        except ValueError:
            self.reply(HTTPStatus.BAD_REQUEST, b"Bad id", "text/plain")
            return
        row = video_row(conn, video_id)
        if row is None:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        try:
            size = os.path.getsize(row["path"])
        except OSError:
            self.reply(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
            return
        range_header = self.headers.get("Range")
        start, end = 0, size - 1
        status = HTTPStatus.OK
        if range_header:
            match = re.match(r"bytes=(\d*)-(\d*)", range_header)
            if not match:
                self.reply(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"Bad range", "text/plain")
                return
            if match.group(1):
                start = int(match.group(1))
            if match.group(2):
                end = min(int(match.group(2)), size - 1)
            if start > end or start >= size:
                self.reply(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"Bad range", "text/plain")
                return
            status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(row["path"], "rb") as source:
            source.seek(start)
            remaining = length
            while remaining > 0:
                chunk = source.read(min(1 << 20, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def json(self, status, data):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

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
    parser = argparse.ArgumentParser(description="Локальный вертикальный видео-фид")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8126)
    parser.add_argument("--network", default="127.0.0.0/8")
    args = parser.parse_args()
    import ipaddress
    with Server((args.bind, args.port), ipaddress.IPv4Network(args.network)) as server:
        print(f"http://{args.bind}:{args.port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()