# Steam Drop — техническое задание и состояние реализации

Сервис учёта еженедельных дропов Steam Market. Порт **8133**, доступ только из LAN
(`http://192.168.0.122:8133/`), Python 3.12+, только stdlib, данные в SQLite.

## 1. Модель недели

- Неделя фарма: **среда 00:00 → вторник 23:59** (7 дней: ср, чт, пт, сб, вс, пн, вт).
- **Вторник — последний день**; новый дроп приходит **в среду 00:00**.
- «Неделя» идентифицируется началом (среда) и хранится как unix-timestamp.
- Предмет привязывается к неделе целиком, без точной даты: неважно, выбит кейс
  в среду или в воскресенье — это одна и та же неделя.

## 2. Функционал

### 2.1. Предметы (`drops`)

- Добавление, редактирование, удаление.
- Поля: название, качество, цель, дата выпадения, приоритет, статус.
- Качество — свободный список пресетов: `Factory New`, `Minimal Wear`,
  `Field-Tested`, `Well-Worn`, `Battle-Scarred`; для кейсов/терминалов можно
  оставить «Не важно».
- Статус: `active` / `dropped`. Отметка «Выбил» ставит статус и закрывает неделю.

### 2.2. Цели (`goals`)

- Несколько целей одновременно, каждая — отдельная запись.
- Цель можно выбрать в форме предмета одним кликом (datalist + чипы).
- Удаление цели не удаляет предметы, у которых она указана.

### 2.3. Шаблоны / избранное (`templates`)

- Сохраняется пара «предмет + качество», чтобы не искать заново.
- Кнопка «в форму» подставляет предмет и качество в форму добавления.

### 2.4. Неделя и дроп

- Карточка недели: даты ср–пн, дата нового дропа, сколько дней осталось.
- Кнопка «Отметить» закрывает неделю; повторное нажатие снимает отметку.
- Отметка недели хранится отдельно от предметов (можно закрыть неделю, не
  выбирая конкретный предмет).

### 2.5. Напоминания

- Каждый день после заданного времени (по умолчанию `09:00`), если неделя не
  закрыта, уходит одно сообщение в Telegram через `notify-bot` (`127.0.0.1:8131`,
  `POST /api/send`, HTML).
- Повторно в тот же день не отправляется.
- Прокси до Telegram отвечает **~80 секунд**, поэтому:
  - таймаут запроса — 120 секунд;
  - отправка выполняется в отдельном потоке, цикл проверки не блокируется;
  - неудачная попытка помечается и повторяется не раньше чем через 30 минут.
- Напоминания можно выключить и поменять время в разделе «Напоминания».

## 3. API

| Метод | Путь | Назначение |
|-------|------|-----------|
| GET | `/api/state` | всё состояние: неделя, предметы, цели, шаблоны, напоминания |
| GET | `/api/week` | неделя + предметы этой недели |
| GET | `/api/items` | список предметов |
| GET | `/api/items/{id}` | один предмет |
| POST | `/api/items` | добавить предмет |
| PUT | `/api/items/{id}` | изменить предмет (частичное обновление) |
| DELETE | `/api/items/{id}` | удалить предмет |
| POST | `/api/week/complete` | `{completed, item_id?}` — закрыть/открыть неделю |
| GET/POST | `/api/goals` | список / добавить цель |
| DELETE | `/api/goals/{id}` | удалить цель |
| GET/POST | `/api/templates` | список / добавить шаблон |
| DELETE | `/api/templates/{id}` | удалить шаблон |
| POST | `/api/reminders` | `{enabled, time}` — настройки напоминаний |
| GET | `/api/status` | краткий статус сервиса |

Ошибки: `{"error": "текст"}` с кодом 400/404/409/503.

## 4. Схема SQLite (`/opt/steam-drop/drop.db`)

```sql
CREATE TABLE drops (
    id INTEGER PRIMARY KEY,
    item_name TEXT NOT NULL,
    quality TEXT NOT NULL DEFAULT '',
    target_date TEXT NOT NULL DEFAULT '',   -- ГГГГ-ММ-ДД
    goal_name TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',  -- active | dropped
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE goals (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL);
CREATE TABLE templates (id INTEGER PRIMARY KEY, item_name TEXT NOT NULL, quality TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE weeks (
    week_start INTEGER PRIMARY KEY,
    drop_completed INTEGER NOT NULL DEFAULT 0,
    completed_at INTEGER,
    completed_item INTEGER,
    notified_day INTEGER,   -- день, когда напоминание доставлено
    attempted INTEGER       -- время последней попытки
);
CREATE TABLE prefs (id INTEGER PRIMARY KEY CHECK (id = 1), reminders INTEGER NOT NULL DEFAULT 1, reminder_time TEXT NOT NULL DEFAULT '09:00');
```

`DEFAULT (unixepoch)` в SQLite не работает (значение не константное) — время
проставляется в коде, это важно при правках схемы.

## 5. Интерфейс

- Стиль как у мейна (8123): бумажная тема `#f4f0e7`, тёмная тема через
  `theme.css`/`theme.js`, masthead с вордмарком и вкладками, метрики в сетке,
  разделы с заголовком и линией.
- Страница одна: метрики (неделя, осталось дней, предметы, дроп), предметы,
  форма добавления, цели, шаблоны, напоминания.
- CSP: `default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';
  img-src 'self' data:; form-action 'self'`, без внешних CDN.

## 6. Эксплуатация

- `steam-drop/steam-drop.service` → `/etc/systemd/system/steam-drop.service`,
  запуск `python3 -I /opt/steam-drop/serve.py --bind 192.168.0.122 --network 192.168.0.0/24 --port 8133`.
- Деплой — через общий `deploy/deploy.sh` (backup, install, enable, restart).
- Сервис добавлен в список «Сервисы» мейна и в проверку доступности.

## 7. Что осталось

- [ ] Поиск предметов через Steam Market API (сейчас название вводится вручную).
- [ ] Подтягивание цены предмета и суммы за неделю (фарм баланса).
- [ ] История недель: что выпало и сколько нафармлено за всё время.
- [ ] Тесты (`tests/conftest.py`, `tests/syntax.sh` пока не покрывают сервис).
