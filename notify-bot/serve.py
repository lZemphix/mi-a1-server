"""HTTP-сервер сервиса уведомлений (порт 8131)."""
import json
import mimetypes
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import bot

WEB_DIR = Path(__file__).parent / "web"
PORT = int(bot.os.environ.get("PORT", "8131"))


class Handler(BaseHTTPRequestHandler):
    server_version = "TelegramNotify/1.0"

    def log_message(self, format, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _document(self, qs):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= 20 * 1024 * 1024:
            return self._json({"ok": False, "error": "плохой размер файла"}, 400)
        name = (qs.get("filename") or ["backup.db"])[0]
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:80] or "backup.db"
        caption = (qs.get("caption") or [""])[0][:200]
        data = self.rfile.read(size)
        return self._json(bot.send_document(name, data, caption))

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path, qs = u.path, urllib.parse.parse_qs(u.query)
        if path in ("/", "/index.html"):
            return self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            fp = WEB_DIR / path[len("/static/"):]
            if fp.exists() and fp.is_file():
                return self._send(200, fp.read_bytes(), mimetypes.guess_type(str(fp))[0] or "application/octet-stream")
            return self._send(404, b"not found")
        if path == "/api/status":
            c = bot.load()
            return self._json({"configured": bot.configured(), "transport": c["transport"], "worker_url": c["worker_url"]})
        if path == "/api/help":
            return self._json({"chat_id": (qs.get("id") or [""])[0]})
        return self._send(404, b"not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path == "/api/document":
            return self._document(qs)
        try:
            data = json.loads(self._body() or b"{}")
        except Exception:
            data = {}
        if path == "/api/config":
            bot.save({
                "token": data.get("token"),
                "chatid": data.get("chatid"),
                "transport": data.get("transport"),
                "worker_url": data.get("worker_url"),
            })
            return self._json({"ok": True, "configured": bot.configured()})
        if path == "/api/test":
            return self._json(bot.send("✅ Тест уведомлений — бот работает"))
        if path == "/api/send":
            text = (data.get("text") or "").strip()
            if not text:
                return self._json({"ok": False, "error": "пустой текст"}, 400)
            return self._json(bot.send(text))
        return self._json({"ok": False, "error": "unknown"}, 404)


def main():
    bot.BASE.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"telegram-notify on :{PORT}  base={bot.BASE}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()