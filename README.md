# mi-a1-server

Исходники двух сервисов, работающих на Xiaomi Mi A1 (postmarketOS, aarch64):

- `snowball/` — портфель Т-Инвестиций (8124, наружу через Caddy 8443).
- `device-status/` — головной сайт «Состояние сервера» (8123) + «Обзор».

## Тесты

Локально:

```bash
python3 -m pytest tests -q
bash tests/syntax.sh
cd tests/layout && npm install && npx playwright install chromium && bash run.sh
```

В CI (GitHub Actions) те же шаги гоняются автоматически на каждый push/PR.

## Деплой

Пока вручную (scp + install + restart). CI/CD-деплой (self-hosted раннер на сервере) — следующим шагом.

## Структура

```
snowball/        app.py storage.py broker.py access.py analytics.py market.py web/
device-status/   serve.py collect.py market.py web/
steam-drop/      serve.py web/  (недельные дропы Steam Market, порт 8133)
tests/           pytest + syntax + layout (Playwright)
deploy/          (деплой-скрипты, позже)
```