"""Telegram-бот уведомлений: конфиг (токен + chat_id) и отправка через прокси или CF-worker."""
import json
import os
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(os.environ.get("NOTIFY_BASE", "/opt/notify-bot"))
CONFIG = BASE / "config.json"
PROXY = os.environ.get("NOTIFY_PROXY", "http://127.0.0.1:10809")
API = "https://api.telegram.org"
DEFAULT_TRANSPORT = "auto"
DEFAULT_WORKER = "https://notify-bot-one.vercel.app"


def load():
    try:
        c = json.loads(CONFIG.read_text())
    except Exception:
        c = {}
    return {
        "token": (c.get("token") or "").strip(),
        "chat_id": (c.get("chat_id") or "").strip(),
        "transport": (c.get("transport") or DEFAULT_TRANSPORT).strip(),
        "worker_url": (c.get("worker_url") or DEFAULT_WORKER).strip(),
    }


def save(cfg):
    BASE.mkdir(parents=True, exist_ok=True)
    cur = load()
    token = cfg.get("token")
    chatid = cfg.get("chatid", cfg.get("chat_id"))
    transport = cfg.get("transport")
    worker_url = cfg.get("worker_url")
    data = {
        "token": (token if token is not None else cur["token"]).strip(),
        "chat_id": (chatid if chatid is not None else cur["chat_id"]).strip(),
        "transport": (transport if transport is not None else cur["transport"]).strip() or DEFAULT_TRANSPORT,
        "worker_url": (worker_url if worker_url is not None else cur["worker_url"]).strip(),
    }
    CONFIG.write_text(json.dumps(data, ensure_ascii=False))


def configured():
    c = load()
    return bool(c.get("token") and c.get("chat_id"))


def _transports(cfg):
    t = (cfg.get("transport") or DEFAULT_TRANSPORT).strip()
    if t == "xray":
        return ["xray"]
    if t == "cfworker":
        return ["cfworker"]
    # auto: сначала воркер-обход (без прокси), xray — крайний вариант.
    return ["cfworker", "xray"]


def _post(url, data, proxy, timeout=15, attempts=5, content_type="application/json"):
    handlers = {"http": proxy, "https": proxy} if proxy else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(handlers))
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": content_type,
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    })
    last = "неизвестная ошибка"
    for _ in range(attempts):
        try:
            r = opener.open(req, timeout=timeout)
            return {"ok": True, "result": json.loads(r.read())}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            return {"ok": False, "error": body, "fatal": 400 <= e.code < 500}
        except Exception as e:
            last = str(e)
            time.sleep(1)
    return {"ok": False, "error": last}


def send_document(filename, data, caption=""):
    """Отправка файла (multipart) через тот же обход, что и текст."""
    cfg = load()
    token = cfg["token"]
    if not token or not cfg["chat_id"]:
        return {"ok": False, "error": "не настроено (токен/chat_id)"}

    boundary = "----SteamDrop" + secrets.token_hex(8)
    chunks = []

    def field(name, value):
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )

    field("chat_id", cfg["chat_id"])
    if caption:
        field("caption", caption)
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
        f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
    )
    chunks.append(data)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    content_type = f"multipart/form-data; boundary={boundary}"

    last = "неизвестная ошибка"
    for name in _transports(cfg):
        if name == "cfworker":
            base = cfg["worker_url"].rstrip("/")
            if not base:
                last = "cfworker: не задан worker_url"
                continue
            res = _post(
                f"{base}/bot{token}/sendDocument", body, None,
                timeout=10, attempts=2, content_type=content_type,
            )
        else:
            res = _post(f"{API}/bot{token}/sendDocument", body, PROXY, content_type=content_type)
        if res.get("ok"):
            return {"ok": True, "result": res["result"]}
        last = f"{name}: {res['error']}"
        if res.get("fatal"):
            return {"ok": False, "error": last}
    return {"ok": False, "error": last}


def send(text):
    cfg = load()
    token = cfg["token"]
    if not token or not cfg["chat_id"]:
        return {"ok": False, "error": "не настроено (токен/chat_id)"}
    data = json.dumps({
        "chat_id": cfg["chat_id"],
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    last = "неизвестная ошибка"
    for name in _transports(cfg):
        if name == "cfworker":
            base = cfg["worker_url"].rstrip("/")
            if not base:
                last = "cfworker: не задан worker_url"
                continue
            # Воркер должен работать как обход БЕЗ прокси: ходим напрямую.
            # DNS отдаёт несколько IP, часть висит — короткий таймаут, чтобы
            # socket.create_connection быстро перебрал адреса.
            res = _post(f"{base}/bot{token}/sendMessage", data, None, timeout=6, attempts=2)
        else:
            res = _post(f"{API}/bot{token}/sendMessage", data, PROXY)
        if res.get("ok"):
            return {"ok": True, "result": res["result"]}
        last = f"{name}: {res['error']}"
        if res.get("fatal"):
            return {"ok": False, "error": last}
    return {"ok": False, "error": last}