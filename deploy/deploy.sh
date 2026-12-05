#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

TS="$(date +%Y%m%d-%H%M%S)"
BACKUP="/root/mi-a1-backup/${TS}"
mkdir -p "$BACKUP"
cp -a /opt/snowball-web "$BACKUP/snowball-web" 2>/dev/null || true
cp -a /opt/device-status "$BACKUP/device-status" 2>/dev/null || true
cp -a /opt/local-music "$BACKUP/local-music" 2>/dev/null || true

echo "== install snowball =="
install -m 644 snowball/*.py /opt/snowball-web/
install -m 644 snowball/web/* /opt/snowball-web/web/

echo "== install device-status =="
install -m 644 device-status/*.py /opt/device-status/
install -m 644 device-status/web/* /opt/device-status/web/

echo "== install local-music =="
install -d /opt/local-music/web
install -m 644 local-music/*.py /opt/local-music/
install -m 644 local-music/web/* /opt/local-music/web/
install -m 644 local-music/local-music.service /etc/systemd/system/local-music.service
python3 -c "import mutagen" 2>/dev/null || pip install --break-system-packages mutagen

echo "== restart services =="
systemctl restart snowball-web device-status
systemctl enable local-music
systemctl restart local-music
sleep 3
systemctl is-active snowball-web device-status local-music

echo "backup: $BACKUP"