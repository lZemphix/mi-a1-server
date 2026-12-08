#!/usr/bin/python3
"""Ежедневный бэкап баз Snowball + отправка файлов в Telegram через notify-bot."""
import glob
import os
import sqlite3
import time
import urllib.parse
import urllib.request

BASE = "/var/lib/snowball-web"
DEST = os.path.join(BASE, "backups")
KEEP_DAYS = 14
DATABASES = ("portfolio.sqlite3", "access.sqlite3")
NOTIFY = "http://127.0.0.1:8131/api/document"
LIMIT = 20 * 1024 * 1024


def send_to_telegram(path, kind):
    size = os.path.getsize(path)
    if size > LIMIT:
        print(f"telegram skipped ({size} bytes > {LIMIT}):", path, flush=True)
        return
    try:
        with open(path, "rb") as source:
            data = source.read()
        name = os.path.basename(path).replace(".sqlite3", ".db")
        caption = "Snowball backup: " + kind
        url = NOTIFY + "?filename=" + urllib.parse.quote(name) + "&caption=" + urllib.parse.quote(caption)
        request = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/octet-stream"}
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            print("telegram:", response.status, response.read(200).decode("utf-8", "replace"), flush=True)
    except Exception as error:  # noqa: BLE001 — бэкап важнее уведомления
        print(f"telegram failed: {type(error).__name__}", flush=True)


def main():
    os.makedirs(DEST, mode=0o700, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for name in DATABASES:
        source = os.path.join(BASE, name)
        if not os.path.exists(source):
            continue
        kind = name.replace(".sqlite3", "")
        target = os.path.join(DEST, kind + "-" + stamp + ".sqlite3")
        with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
        os.chmod(target, 0o600)
        print("backup:", target, flush=True)
        send_to_telegram(target, kind)
    cutoff = time.time() - KEEP_DAYS * 86400
    for path in glob.glob(os.path.join(DEST, "*.sqlite3")):
        if os.path.getmtime(path) < cutoff:
            os.remove(path)
            print("rotate:", path, flush=True)


if __name__ == "__main__":
    main()
