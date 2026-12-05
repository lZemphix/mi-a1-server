"""Локальное музыкальное приложение (v1): медиатека + inbox + поиск/скачивание + стриминг."""
import json
import mimetypes
import os
import re
import shutil
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import library
import sources

BASE = Path(os.environ.get("MUSIC_BASE", "/run/media/greetd/sdcard"))
LIBRARY_DIR = Path(os.environ.get("MUSIC_LIBRARY", str(BASE / "music")))
TEMP_DIR = Path(os.environ.get("MUSIC_TEMP", str(BASE / "music-inbox")))
WEB_DIR = Path(__file__).parent / "web"
PORT = int(os.environ.get("PORT", "8128"))

LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)

_cache = {"lib": None, "inbox": None, "lock": threading.Lock()}


def _scan_lib():
    return library.scan(LIBRARY_DIR)


def _scan_inbox():
    out = []
    for p in sorted(TEMP_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in library.AUDIO_EXT:
            try:
                title, artist, album, dur, cover = library._meta(p)
                out.append({
                    "id": library.track_id(p), "name": p.name,
                    "title": title or p.stem, "artist": artist or "",
                    "duration": int(dur), "cover": cover,
                    "size": p.stat().st_size,
                })
            except Exception:
                continue
    return out


def library_tracks():
    with _cache["lock"]:
        if _cache["lib"] is None:
            _cache["lib"] = _scan_lib()
        return _cache["lib"]


def inbox_tracks():
    with _cache["lock"]:
        if _cache["inbox"] is None:
            _cache["inbox"] = _scan_inbox()
        return _cache["inbox"]


def invalidate():
    with _cache["lock"]:
        _cache["lib"] = None
        _cache["inbox"] = None


def _find_track(tid):
    for t in library_tracks():
        if t["id"] == tid:
            return LIBRARY_DIR, t
    for t in inbox_tracks():
        if t["id"] == tid:
            return TEMP_DIR, t
    return None, None


class Handler(BaseHTTPRequestHandler):
    server_version = "LocalMusic/1.0"

    def log_message(self, format, *args):
        pass

    # --- утилиты ---
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _serve_file(self, path: Path):
        if not path.exists() or not path.is_file():
            self._send(404, b"not found")
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        size = path.stat().st_size
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        status = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                end = min(end, size - 1)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(chunk)

    # --- GET ---
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path, qs = u.path, urllib.parse.parse_qs(u.query)
        if path == "/" or path == "/index.html":
            return self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/manifest.webmanifest":
            return self._send(200, (WEB_DIR / "manifest.webmanifest").read_bytes(), "application/manifest+json")
        if path == "/sw.js":
            return self._send(200, (WEB_DIR / "sw.js").read_bytes(), "application/javascript")
        if path.startswith("/static/"):
            fp = WEB_DIR / path[len("/static/"):]
            if fp.exists() and fp.is_file():
                return self._send(200, fp.read_bytes(), mimetypes.guess_type(str(fp))[0] or "application/octet-stream")
            return self._send(404, b"not found")
        if path == "/api/library":
            return self._json({"tracks": library_tracks()})
        if path == "/api/inbox":
            return self._json({"tracks": inbox_tracks()})
        if path == "/api/search":
            q = (qs.get("q") or [""])[0]
            return self._json({"results": sources.search(q) if q else []})
        if path.startswith("/media/"):
            tid = path[len("/media/"):]
            for t in library_tracks():
                if t["id"] == tid:
                    return self._serve_file(Path(t["path"]))
            for t in inbox_tracks():
                if t["id"] == tid:
                    return self._serve_file(TEMP_DIR / t["name"])
            return self._send(404, b"not found")
        if path.startswith("/temp/"):
            name = path[len("/temp/"):]
            fp = TEMP_DIR / name
            return self._serve_file(fp)
        return self._send(404, b"not found")

    # --- POST ---
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            data = json.loads(self._body() or b"{}")
        except Exception:
            data = {}
        if path == "/api/download":
            url = (data.get("url") or "").strip()
            if not url:
                return self._json({"ok": False, "error": "Нет ссылки"}, 400)
            res = sources.download(url, str(TEMP_DIR))
            invalidate()
            return self._json(res)
        if path == "/api/keep":
            tid = data.get("id") or ""
            base, t = _find_track(tid)
            if base != TEMP_DIR or not t:
                return self._json({"ok": False, "error": "Не найдено в inbox"}, 404)
            src = TEMP_DIR / t["name"]
            dst = LIBRARY_DIR / t["name"]
            if dst.exists():
                dst = LIBRARY_DIR / (Path(t["name"]).stem + "_" + tid[:6] + Path(t["name"]).suffix)
            shutil.move(str(src), str(dst))
            invalidate()
            return self._json({"ok": True})
        if path == "/api/delete":
            tid = data.get("id")
            base, t = _find_track(tid)
            if base != TEMP_DIR or not t:
                return self._json({"ok": False, "error": "Не найдено в inbox"}, 404)
            (TEMP_DIR / t["name"]).unlink(missing_ok=True)
            invalidate()
            return self._json({"ok": True})
        if path == "/api/rescan":
            invalidate()
            return self._json({"ok": True})
        return self._json({"ok": False, "error": "unknown"}, 404)


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"local-music on :{PORT}  library={LIBRARY_DIR}  temp={TEMP_DIR}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()