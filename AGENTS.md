# AGENTS.md

## Working rule
**Do not start any action (edit, deploy, install, restart, etc.) without the user's explicit instruction.** Discuss and propose first; act only when told.

## What this repo is
Monorepo of **independent Python-stdlib HTTP services** (no web framework, no `requirements.txt`) running on a Xiaomi Mi A1 (postmarketOS edge, aarch64, musl). Each service = `serve.py` (snowball uses `app.py`) + `web/` static, deployed to `/opt/<name>` and run as a systemd unit.

| dir | port | role |
|-----|------|------|
| `device-status/` | 8123 | **«мейн»** — head site (state + «Сервисы» + «Обзор») |
| `snowball/` | 8124 (Caddy 8443) | Т-Инвестиции portfolio |
| `local-tiktok/` | 8126 | local video feed |
| `local-music/` | 8128 | local music (RuTube source) |
| `xray-panel/` | 8130 | xray-core routing panel («local-happ») |
| `notify-bot/` | 8131 | Telegram notify bot («telegram-notify») |
| `linkstash/` | 8132 | bookmarks/links with password («linkstash») |
| `steam-drop/` | 8133 | weekly Steam Market drops tracker («Steam Drop») |

"Мейн" always means the 8123 head site; name other services explicitly.

## Deploy (manual CD — there is no auto-deploy)
1. `git push` to `origin/main` (public repo `git@github.com:lZemphix/mi-a1-server.git`).
2. On the server: `sudo git -C /root/mi-a1-server pull && sudo bash /root/mi-a1-server/deploy/deploy.sh`.
3. `deploy.sh` backs up `/opt/*` to `/root/mi-a1-backup/<ts>`, installs files, restarts services, prints `systemctl is-active`.

**When adding a service, update `deploy.sh`**: backup line, install block, `enable`+`restart`, and the final `is-active` list. `local-tiktok/` is intentionally NOT in `deploy.sh` (deployed manually).

## Server access
`ssh zemphix@192.168.0.122`; sudo password is in `.acc` (gitignored — never commit or echo it). `sudo` needs a tty/`-S` in non-interactive SSH.

## Tests (no lint/typecheck configured)
```bash
python3 -m pytest tests -q          # snowball + device-status only
bash tests/syntax.sh                # py_compile + node --check
cd tests/layout && npm install && npx playwright install chromium && bash run.sh
```
CI (`.github/workflows/ci.yml`) runs exactly these on every push/PR.
**Gotcha:** `tests/conftest.py` only adds `snowball/` and `device-status/` to `sys.path`, and `syntax.sh` only scans those two dirs — the newer services (`local-music`, `local-tiktok`, `xray-panel`, `notify-bot`) are **not** covered. Extend both when you want them tested. Layout test copies `snowball/web` and needs `CHROME_PATH` (CI sets it via playwright).

## Conventions & gotchas
- **CSP is strict** (`default-src 'none'`) on snowball/device-status; external assets must be proxied through the backend, not linked.
- Services bind `0.0.0.0` but device-status filters by `Host`/network — use the LAN IP (`192.168.0.122`) when curling it locally, not `127.0.0.1`.
- `local-music`: YouTube/SoundCloud are unreachable from the server → source is **RuTube** (`rutube.ru/api/search/video/` + yt-dlp `-x --audio-format mp3`); needs `ffmpeg` (installed via apk). Library on SD `/run/media/greetd/sdcard/music`, temp `…/music-inbox`.
- `xray-panel`: needs `/opt/xray/xray` (Xray-linux-arm64-v8a) + `geosite.dat`/`geoip.dat` (Loyalsoldier). Subscription is a Happ-UA JSON array of full xray configs; Happ-only `geosite:/geoip:` categories are stripped via `xray run -test` before start. Default mode = full proxy (10809); `via-proxy` shell fn uses `http_proxy=127.0.0.1:10809`.
- `notify-bot`: Telegram API напрямую в РФ недоступен, а `workers.dev` блокируется по SNI. Воркер-обход живёт на Vercel (`https://notify-bot-one.vercel.app`, файлы `notify-bot/vercel.json` + `notify-bot/api/proxy.js`, деплой `npx vercel --prod` из `notify-bot/`). Транспорт `cfworker` ходит без прокси; `xray` — крайний вариант. Config в `/opt/notify-bot/config.json`.
- `steam-drop`: неделя фарма = **ср 00:00 → вт 23:59**, новый дроп в среду 00:00 (вторник — последний день). Напоминания шлёт через `notify-bot` (воркер на Vercel, прокси не нужен); неудачная попытка повторяется не раньше чем через 30 минут. БД — `/opt/steam-drop/drop.db`, вход только с LAN (`192.168.0.122:8133`). Бэкапы: `steam-drop-backup.timer` (daily) → `/var/lib/steam-drop/backups`, 14 дней, каждый файл уходит документом в Telegram через `POST /api/document` у notify-bot.
- Python 3.12+ target; stdlib only. `mutagen` is the only pip dep (local-music).
- `Вставленное изображение.png` is the source for `snowball/web/logo.png` (also copied to `device-status/web/logo.png`).