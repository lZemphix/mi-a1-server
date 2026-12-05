"""HTTP-сервер xray-панели (порт 8130)."""
import json
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import panel

WEB_DIR = Path(__file__).parent / "web"
PORT = int(panel.os.environ.get("PORT", "8130"))


class Handler(BaseHTTPRequestHandler):
    server_version = "XrayPanel/1.0"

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
            return self._json(panel.status())
        if path == "/api/servers":
            if not panel.STATE["servers"]:
                panel.refresh_subscription()
            return self._json({"servers": panel.STATE["servers"]})
        if path == "/api/ping":
            idx = qs.get("index", [None])[0]
            idx = int(idx) if idx is not None else None
            return self._json(panel.ping(idx))
        return self._send(404, b"not found")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            data = json.loads(self._body() or b"{}")
        except Exception:
            data = {}
        if path == "/api/select":
            return self._json(panel.select_server(data.get("index")))
        if path == "/api/start":
            return self._json(panel.start_xray())
        if path == "/api/stop":
            return self._json(panel.stop_xray())
        if path == "/api/mode":
            return self._json(panel.set_mode(data.get("mode")))
        if path == "/api/refresh":
            r = panel.refresh_subscription()
            g = panel.download_geos()
            return self._json({"sub": r, "geo": g})
        return self._json({"ok": False, "error": "unknown"}, 404)


def main():
    panel.bootstrap()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"xray-panel on :{PORT}  base={panel.BASE}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()