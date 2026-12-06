"""Linkstash — закладки-ссылки с авторизацией по паролю (порт 8132)."""
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import sqlite3
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(os.environ.get("LINKSTASH_BASE", "/opt/linkstash"))
WEB = Path(__file__).parent / "web"
CONFIG = BASE / "config.json"
DB = BASE / "links.sqlite3"
PORT = int(os.environ.get("PORT", "8132"))
COOKIE = "ls_sid"
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
MAX_IMAGE = 2 * 1024 * 1024


def load_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


def save_config(cfg):
    BASE.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg))


def _secret():
    cfg = load_config()
    if not cfg.get("secret"):
        cfg["secret"] = secrets.token_hex(32)
        save_config(cfg)
    return cfg["secret"]


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return salt.hex(), digest.hex()


def verify_password(password, salt_hex, hash_hex):
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return hmac.compare_digest(digest.hex(), hash_hex)


def make_sid():
    expiry = int(time.time()) + 7 * 86400
    signature = hmac.new(_secret().encode(), str(expiry).encode(), hashlib.sha256).hexdigest()
    return f"{expiry}.{signature}"


def valid_sid(sid):
    try:
        expiry, signature = sid.split(".")
        if int(expiry) < time.time():
            return False
        good = hmac.new(_secret().encode(), expiry.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, good)
    except (ValueError, AttributeError):
        return False


def db():
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    BASE.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS links ("
            "id INTEGER PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, "
            "image TEXT, created INTEGER NOT NULL, updated INTEGER NOT NULL)"
        )


def clean_url(value):
    value = (value or "").strip()
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return value


def clean_image(value):
    value = (value or "").strip()
    if not value:
        return None
    if not value.startswith("data:image/") or ";base64," not in value:
        return None
    if len(value) > MAX_IMAGE:
        return None
    return value


class Handler(BaseHTTPRequestHandler):
    server_version = "Linkstash/1.0"

    def log_message(self, format, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200, headers=None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", headers)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 3 * 1024 * 1024:
            return b""
        return self.rfile.read(length) if length else b""

    def _authed(self):
        raw = self.headers.get("Cookie")
        if not raw:
            return False
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except CookieError:
            return False
        morsel = jar.get(COOKIE)
        return bool(morsel and valid_sid(morsel.value))

    def _cookie(self, value, max_age):
        return ("Set-Cookie",
                f"{COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            target = (WEB / name).resolve()
            if target.is_file() and target.parent == WEB.resolve():
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                return self._send(200, target.read_bytes(), ctype)
            return self._send(404, b"not found")
        if path == "/api/me":
            cfg = load_config()
            return self._json({"configured": bool(cfg.get("password_hash")), "authed": self._authed()})
        if path == "/api/links":
            if not self._authed():
                return self._json({"error": "unauthorized"}, 401)
            with db() as conn:
                rows = [dict(r) for r in conn.execute(
                    "SELECT id, title, url, image, created, updated FROM links ORDER BY created DESC")]
            return self._json({"links": rows})
        return self._send(404, b"not found")

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            data = json.loads(self._body() or b"{}")
        except ValueError:
            data = {}
        cfg = load_config()

        if path == "/api/setup":
            if cfg.get("password_hash"):
                return self._json({"error": "уже настроено"}, 400)
            password = (data.get("password") or "").strip()
            if len(password) < 4:
                return self._json({"error": "пароль от 4 символов"}, 400)
            salt, digest = hash_password(password)
            cfg.update(password_hash=digest, salt=salt)
            save_config(cfg)
            name, value = self._cookie(make_sid(), 7 * 86400)
            return self._json({"ok": True}, headers={name: value})

        if path == "/api/login":
            if not cfg.get("password_hash"):
                return self._json({"error": "не настроено"}, 400)
            password = (data.get("password") or "").strip()
            if not verify_password(password, cfg.get("salt", ""), cfg.get("password_hash", "")):
                return self._json({"error": "неверный пароль"}, 401)
            name, value = self._cookie(make_sid(), 7 * 86400)
            return self._json({"ok": True}, headers={name: value})

        if path == "/api/logout":
            name, value = self._cookie("", 0)
            return self._json({"ok": True}, headers={name: value})

        if not self._authed():
            return self._json({"error": "unauthorized"}, 401)

        if path == "/api/save":
            title = (data.get("title") or "").strip()
            url = clean_url(data.get("url"))
            image = clean_image(data.get("image"))
            if not title or not url:
                return self._json({"error": "нужны название и корректный URL"}, 400)
            if data.get("image") and image is None:
                return self._json({"error": "картинка: data:image base64 до 2 МБ"}, 400)
            now = int(time.time())
            with db() as conn:
                if data.get("id"):
                    cur = conn.execute(
                        "UPDATE links SET title=?, url=?, image=?, updated=? WHERE id=?",
                        (title, url, image, now, int(data["id"])))
                else:
                    cur = conn.execute(
                        "INSERT INTO links (title, url, image, created, updated) VALUES (?,?,?,?,?)",
                        (title, url, image, now, now))
                    return self._json({"ok": True, "id": cur.lastrowid})
            return self._json({"ok": True})

        if path == "/api/delete":
            with db() as conn:
                conn.execute("DELETE FROM links WHERE id=?", (int(data.get("id") or 0),))
            return self._json({"ok": True})

        return self._json({"error": "unknown"}, 404)


def main():
    init_db()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"linkstash on :{PORT}  base={BASE}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()