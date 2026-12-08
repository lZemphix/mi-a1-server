#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

TS="$(date +%Y%m%d-%H%M%S)"
BACKUP="/root/mi-a1-backup/${TS}"
mkdir -p "$BACKUP"
cp -a /opt/snowball-web "$BACKUP/snowball-web" 2>/dev/null || true
cp -a /opt/device-status "$BACKUP/device-status" 2>/dev/null || true
cp -a /opt/local-music "$BACKUP/local-music" 2>/dev/null || true
cp -a /opt/xray-panel "$BACKUP/xray-panel" 2>/dev/null || true
cp -a /opt/xray "$BACKUP/xray" 2>/dev/null || true
cp -a /opt/notify-bot "$BACKUP/notify-bot" 2>/dev/null || true
cp -a /opt/linkstash "$BACKUP/linkstash" 2>/dev/null || true
cp -a /opt/steam-drop "$BACKUP/steam-drop" 2>/dev/null || true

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

echo "== install xray-panel =="
install -d /opt/xray-panel/web /opt/xray
install -m 644 xray-panel/*.py /opt/xray-panel/
install -m 644 xray-panel/web/* /opt/xray-panel/web/
install -m 644 xray-panel/xray-panel.service /etc/systemd/system/xray-panel.service
install -m 644 xray-panel/xray-core.service /etc/systemd/system/xray-core.service
if [ ! -x /opt/xray/xray ]; then
  command -v unzip >/dev/null || apk add --no-cache unzip
  if curl -fsSL -o /tmp/xray.zip https://github.com/XTLS/Xray-core/releases/latest/download/Xray-linux-arm64-v8a.zip; then
    unzip -o /tmp/xray.zip -d /opt/xray >/dev/null
    chmod +x /opt/xray/xray
  else
    echo "WARN: xray download failed"
  fi
fi
curl -fsSL -o /opt/xray/geosite.dat https://cdn.jsdelivr.net/gh/hydraponique/roscomvpn-geosite@HEAD/release/geosite.dat || true
curl -fsSL -o /opt/xray/geoip.dat https://cdn.jsdelivr.net/gh/hydraponique/roscomvpn-geoip@HEAD/release/geoip.dat || true

echo "== install notify-bot =="
install -d /opt/notify-bot/web
install -m 644 notify-bot/*.py /opt/notify-bot/
install -m 644 notify-bot/web/* /opt/notify-bot/web/
install -m 644 notify-bot/notify-bot.service /etc/systemd/system/notify-bot.service

echo "== install linkstash =="
install -d /opt/linkstash/web
install -m 644 linkstash/*.py /opt/linkstash/
install -m 644 linkstash/web/* /opt/linkstash/web/
install -m 644 linkstash/linkstash.service /etc/systemd/system/linkstash.service

echo "== install steam-drop =="
install -d /opt/steam-drop/web
install -m 644 steam-drop/serve.py /opt/steam-drop/
install -m 644 steam-drop/web/* /opt/steam-drop/web/
install -m 644 steam-drop/steam-drop.service /etc/systemd/system/steam-drop.service

echo "== install snowball backup =="
install -m 755 deploy/snowball-backup.py /usr/local/sbin/snowball-backup.py
install -m 644 deploy/snowball-backup.service /etc/systemd/system/snowball-backup.service
install -m 644 deploy/snowball-backup.timer /etc/systemd/system/snowball-backup.timer

echo "== install steam-drop backup =="
install -m 755 deploy/steam-drop-backup.py /usr/local/sbin/steam-drop-backup.py
install -m 644 deploy/steam-drop-backup.service /etc/systemd/system/steam-drop-backup.service
install -m 644 deploy/steam-drop-backup.timer /etc/systemd/system/steam-drop-backup.timer

echo "== restart services =="
systemctl restart snowball-web device-status
systemctl enable local-music
systemctl restart local-music
systemctl enable xray-panel
systemctl restart xray-panel
systemctl enable notify-bot
systemctl restart notify-bot
systemctl enable linkstash
systemctl restart linkstash
systemctl enable steam-drop
systemctl restart steam-drop
systemctl daemon-reload
systemctl enable --now steam-drop-backup.timer
systemctl enable --now snowball-backup.timer
sleep 3
systemctl is-active snowball-web device-status local-music xray-panel notify-bot linkstash steam-drop snowball-backup.timer steam-drop-backup.timer

echo "backup: $BACKUP"