"""Внешний источник: RuTube (доступен в РФ). Поиск через API, скачивание через yt-dlp."""
import json
import os
import subprocess
import urllib.parse

YTDLP = os.environ.get("YTDLP", "/usr/bin/yt-dlp")
RUTUBE_SEARCH = "https://rutube.ru/api/search/video/"


def search(query: str, n: int = 20) -> list:
    url = RUTUBE_SEARCH + "?" + urllib.parse.urlencode({"query": query})
    try:
        cp = subprocess.run(
            ["curl", "-s", "-m", "15", "-A", "Mozilla/5.0", url],
            capture_output=True, text=True, timeout=30,
        )
        data = json.loads(cp.stdout)
    except Exception:
        return []
    out = []
    for r in data.get("results", [])[:n]:
        vid = r.get("id")
        if not vid:
            continue
        author = r.get("author")
        if isinstance(author, dict):
            author = author.get("name") or ""
        out.append({
            "id": vid,
            "title": r.get("title") or "",
            "uploader": author or "",
            "duration": int(r.get("duration") or 0),
            "url": r.get("video_url") or f"https://rutube.ru/video/{vid}/",
            "thumbnail": r.get("thumbnail_url") or "",
        })
    return out


def download(url: str, temp_dir: str) -> dict:
    """Скачивает bestaudio (mp3) в temp_dir. Возвращает {ok, path?, error?}."""
    os.makedirs(temp_dir, exist_ok=True)
    before = set(os.listdir(temp_dir))
    try:
        subprocess.run(
            [YTDLP, "--no-playlist", "-f", "best", "-x", "--audio-format", "mp3",
             "-o", os.path.join(temp_dir, "%(id)s.%(ext)s"), url],
            capture_output=True, text=True, timeout=900,
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}
    new = [f for f in os.listdir(temp_dir) if f not in before]
    new.sort(key=lambda f: os.path.getmtime(os.path.join(temp_dir, f)))
    if not new:
        return {"ok": False, "error": "Файл не скачан (источник недоступен)"}
    path = os.path.join(temp_dir, new[-1])
    return {"ok": True, "path": path, "name": new[-1]}