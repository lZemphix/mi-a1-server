"""Внешние источники: поиск и скачивание через yt-dlp (без ffmpeg)."""
import json
import os
import subprocess
import time

YTDLP = os.environ.get("YTDLP", "/usr/bin/yt-dlp")


def search(query: str, n: int = 20) -> list:
    try:
        cp = subprocess.run(
            [YTDLP, "--no-warnings", "--dump-json", "--flat-playlist", f"ytsearch{n}:{query}"],
            capture_output=True, text=True, timeout=60,
        )
    except Exception:
        return []
    out = []
    for line in cp.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            j = json.loads(line)
        except Exception:
            continue
        vid = j.get("id")
        out.append({
            "id": vid,
            "title": j.get("title") or "",
            "uploader": j.get("uploader") or j.get("channel") or "",
            "duration": int(j.get("duration") or 0),
            "url": j.get("url") or (f"https://youtu.be/{vid}" if vid else ""),
            "thumbnail": j.get("thumbnail") or "",
        })
    return out


def download(url: str, temp_dir: str) -> dict:
    """Скачивает bestaudio в temp_dir. Возвращает {ok, path?, error?}."""
    os.makedirs(temp_dir, exist_ok=True)
    before = set(os.listdir(temp_dir))
    try:
        subprocess.run(
            [YTDLP, "--no-playlist", "-f", "bestaudio",
             "-o", os.path.join(temp_dir, "%(id)s.%(ext)s"), url],
            capture_output=True, text=True, timeout=900,
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}
    new = [f for f in os.listdir(temp_dir) if f not in before]
    # самый свежий новый файл
    new.sort(key=lambda f: os.path.getmtime(os.path.join(temp_dir, f)))
    if not new:
        return {"ok": False, "error": "Файл не скачан (источник недоступен)"}
    path = os.path.join(temp_dir, new[-1])
    return {"ok": True, "path": path, "name": new[-1], "ts": time.time()}