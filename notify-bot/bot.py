"""Telegram-бот уведомлений: конфиг (токен + chat_id) и отправка через прокси."""
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(os.environ.get("NOTIFY_BASE", "/opt/notify-bot"))
CONFIG = BASE / "config.json"
PROXY = os.environ.get("NOTIFY_PROXY", "http://127.0.0.1:10809")
API = "https://api.telegram.org"


def load():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {"token": "", "chat_id": ""}


def save(cfg):
    BASE.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({
        "token": (cfg.get("token") or "").strip(),
        "chat_id": (cfg.get("chat_id") or "").strip(),
    }))


def configured():
    c = load()
    return bool(c.get("token") and c.get("chat_id"))


def send(text):
    cfg = load()
    if not cfg.get("token") or not cfg.get("chat_id"):
        return {"ok": False, "error": "не настроено (токен/chat_id)"}
    url = f"{API}/bot{cfg['token']}/sendMessage"
    data = json.dumps({
        "chat_id": cfg["chat_id"],
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
    )
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    last = "неизвестная ошибка"
    for attempt in range(5):
        try:
            r = opener.open(req, timeout=15)
            return {"ok": True, "result": json.loads(r.read())}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            return {"ok": False, "error": body}
        except Exception as e:
            last = str(e)
            time.sleep(1)
    return {"ok": False, "error": last}