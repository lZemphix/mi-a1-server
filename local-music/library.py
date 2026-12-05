"""Локальная медиатека: сканирование, метаданные (mutagen), обложки."""
import base64
import hashlib
from pathlib import Path

from mutagen import File as MutagenFile

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav", ".wma", ".aiff"}


def track_id(path) -> str:
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]


def _first(tags, *keys):
    for k in keys:
        try:
            v = tags.get(k)
        except Exception:
            v = None
        if v:
            return str(v[0]) if isinstance(v, list) else str(v)
    return None


def _cover(audio):
    try:
        tags = audio.tags
        if not tags:
            return None
        pics = tags.getall("APIC") if hasattr(tags, "getall") else []
        if pics:
            return "data:%s;base64,%s" % (pics[0].mime, base64.b64encode(pics[0].data).decode())
        covr = tags.get("covr")
        if covr:
            return "data:image/jpeg;base64," + base64.b64encode(bytes(covr[0])).decode()
    except Exception:
        pass
    return None


def _meta(path: Path):
    title = artist = album = None
    dur = 0.0
    cover = None
    try:
        a = MutagenFile(str(path))
        if a is not None:
            info = getattr(a, "info", None)
            dur = float(getattr(info, "length", 0) or 0)
            tags = a.tags or {}
            title = _first(tags, "TIT2", "title", "\xa9nam")
            artist = _first(tags, "TPE1", "artist", "\xa9ART")
            album = _first(tags, "TALB", "album", "\xa9alb")
            cover = _cover(a)
    except Exception:
        pass
    return title, artist, album, dur, cover


def scan(root) -> list:
    out = []
    root = Path(root)
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXT:
            continue
        try:
            title, artist, album, dur, cover = _meta(p)
            out.append({
                "id": track_id(p),
                "title": title or p.stem,
                "artist": artist or "",
                "album": album or "",
                "duration": int(dur),
                "cover": cover,
                "size": p.stat().st_size,
                "path": str(p),
            })
        except Exception:
            continue
    return out