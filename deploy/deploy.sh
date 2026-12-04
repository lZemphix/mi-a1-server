#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

TS="$(date +%Y%m%d-%H%M%S)"
BACKUP="/root/mi-a1-backup/${TS}"
mkdir -p "$BACKUP"
cp -a /opt/snowball-web "$BACKUP/snowball-web" 2>/dev/null || true
cp -a /opt/device-status "$BACKUP/device-status" 2>/dev/null || true

echo "== install snowball =="
install -m 644 snowball/*.py /opt/snowball-web/
install -m 644 snowball/web/* /opt/snowball-web/web/

echo "== install device-status =="
install -m 644 device-status/*.py /opt/device-status/
install -m 644 device-status/web/* /opt/device-status/web/

echo "== restart services =="
systemctl restart snowball-web device-status
sleep 3
systemctl is-active snowball-web device-status

echo "backup: $BACKUP"