#!/usr/bin/python3
"""Ежедневный бэкап базы Steam Drop + отправка файла в Telegram через notify-bot."""
import glob
import os
import sqlite3
import time
import urllib.request

BASE = "/opt/steam-drop"
DEST = "/var/lib/steam-drop/backups"
KEEP_DAYS = 14
NOTIFY = "http://127.0.0.1:8131/api/document"


def send_to_telegram(path):
    try:
        with open(path, "rb") as source:
            data = source.read()
        name = os.path.basename(path).replace(".sqlite3", ".db")
        url = f"{NOTIFY}?filename={name}&caption=Steam%20Drop%20backup"
        request = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/octet-stream"}
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            print("telegram:", response.status, response.read(200).decode("utf-8", "replace"), flush=True)
    except Exception as error:  # noqa: BLE001 — бэкап важнее уведомления
        print(f"telegram failed: {type(error).__name__}", flush=True)


def main():
    os.makedirs(DEST, mode=0o700, exist_ok=True)
    source = os.path.join(BASE, "drop.db")
    if not os.path.exists(source):
        print("no database", flush=True)
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = os.path.join(DEST, "drop-" + stamp + ".sqlite3")
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    os.chmod(target, 0o600)
    print("backup:", target, flush=True)
    send_to_telegram(target)
    cutoff = time.time() - KEEP_DAYS * 86400
    for path in glob.glob(os.path.join(DEST, "*.sqlite3")):
        if os.path.getmtime(path) < cutoff:
            os.remove(path)
            print("rotate:", path, flush=True)


if __name__ == "__main__":
    main()
