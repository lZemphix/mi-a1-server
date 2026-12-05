import json
import sqlite3
import time
from base64 import b64encode
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from analytics import SCHEMA as ANALYTICS_SCHEMA


INTERVAL = 15 * 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    broker_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS snapshots (
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    slot INTEGER NOT NULL,
    captured INTEGER NOT NULL,
    total TEXT NOT NULL,
    portfolio TEXT NOT NULL,
    PRIMARY KEY (account_id, slot)
);
CREATE TABLE IF NOT EXISTS instruments (
    id TEXT PRIMARY KEY,
    ticker TEXT NOT NULL,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS instrument_logos (
    id TEXT PRIMARY KEY REFERENCES instruments(id),
    png BLOB,
    checked INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sync (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL,
    checked INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS preferences (
    user_id TEXT PRIMARY KEY,
    weather_city TEXT
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    updated INTEGER NOT NULL
);
"""


class Store:
    def __init__(self, path):
        self.path = path
        with self.connection() as conn:
            conn.executescript(SCHEMA + ANALYTICS_SCHEMA)

    @contextmanager
    def connection(self, readonly=False):
        if readonly:
            address = self.path.resolve().as_uri() + "?mode=ro"
            connection = sqlite3.connect(address, uri=True, timeout=4)
        else:
            connection = sqlite3.connect(self.path, timeout=4)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def sync(self, state):
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO sync VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "state=excluded.state, checked=excluded.checked",
                (state, int(time.time())),
            )

    def account_result(self, broker_id, name, captured, portfolio=None, error=None):
        with self.connection() as conn:
            account = conn.execute(
                "INSERT INTO accounts (broker_id, name, error) VALUES (?, ?, ?) "
                "ON CONFLICT(broker_id) DO UPDATE SET name=excluded.name, error=excluded.error "
                "RETURNING id",
                (broker_id, name, error),
            ).fetchone()
            if portfolio is not None:
                conn.execute(
                    "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(account_id, slot) DO UPDATE SET captured=excluded.captured, "
                    "total=excluded.total, portfolio=excluded.portfolio "
                    "WHERE excluded.captured >= snapshots.captured",
                    (
                        account["id"], captured // INTERVAL, captured,
                        portfolio["total"]["value"], json.dumps(portfolio, ensure_ascii=False),
                    ),
                )

    def metadata(self):
        with self.connection(readonly=True) as conn:
            return {row["id"]: (row["ticker"], row["name"]) for row in conn.execute(
                "SELECT id, ticker, name FROM instruments"
            )}

    def checked_logos(self):
        with self.connection(readonly=True) as conn:
            return {row["id"] for row in conn.execute(
                "SELECT id FROM instrument_logos WHERE png IS NOT NULL OR checked>=?",
                (int(time.time()) - 86_400,),
            )}

    def save_metadata(self, items, logos=()):
        with self.connection() as conn:
            conn.executemany(
                "INSERT INTO instruments VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "ticker=excluded.ticker, name=excluded.name",
                items,
            )
            checked = int(time.time())
            conn.executemany(
                "INSERT INTO instrument_logos VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "png=excluded.png, checked=excluded.checked",
                ((identifier, png, checked) for identifier, png in logos),
            )

    def _open_prices(self, conn, account_id, since):
        row = conn.execute(
            "SELECT portfolio FROM snapshots WHERE account_id=? AND captured>=? ORDER BY slot ASC LIMIT 1",
            (account_id, since),
        ).fetchone()
        if row is None:
            return {}
        portfolio = json.loads(row["portfolio"])
        return {
            item["instrument"]: item["price"]["value"]
            for item in portfolio.get("positions", [])
            if item.get("instrument") and item.get("price")
        }

    def _yoc(self, conn, account_id, since):
        totals = {}
        for row in conn.execute(
            "SELECT instrument, currency, value FROM operations "
            "WHERE occurred>=? AND kind IN ('DIVIDEND','COUPON') AND value IS NOT NULL "
            "AND (? IS NULL OR account_id=?)",
            (since, account_id, account_id),
        ):
            if not row["instrument"]:
                continue
            bucket = totals.setdefault(row["instrument"], {})
            bucket[row["currency"]] = bucket.get(row["currency"], Decimal(0)) + Decimal(row["value"])
        return totals

    def _ratings(self, conn, account_id, portfolio, now):
        info = {}
        for row in conn.execute(
            "SELECT instrument, currency, value, occurred FROM operations "
            "WHERE kind IN ('DIVIDEND','COUPON') AND value IS NOT NULL AND instrument!='' "
            "AND occurred>=? AND (? IS NULL OR account_id=?)",
            (now - 730 * 86_400, account_id, account_id),
        ):
            entry = info.setdefault(row["instrument"], {"cur": {}, "prev": {}, "amounts": []})
            value = Decimal(row["value"])
            if row["occurred"] >= now - 365 * 86_400:
                entry["cur"][row["currency"]] = entry["cur"].get(row["currency"], Decimal(0)) + value
                entry["amounts"].append(value)
            else:
                entry["prev"][row["currency"]] = entry["prev"].get(row["currency"], Decimal(0)) + value
        series = {}
        for row in conn.execute(
            "SELECT portfolio FROM snapshots WHERE (? IS NULL OR account_id=?) ORDER BY slot DESC LIMIT 60",
            (account_id, account_id),
        ):
            if not row["portfolio"]:
                continue
            for item in json.loads(row["portfolio"]).get("positions", []):
                if item.get("instrument") and item.get("price"):
                    series.setdefault(item["instrument"], []).append(Decimal(item["price"]["value"]))
        ratings = {}
        for item in portfolio["positions"]:
            price = item.get("price")
            quantity = Decimal(item.get("quantity") or 0)
            if not price or not quantity:
                continue
            currency = price.get("currency", "RUB")
            entry = info.get(item.get("instrument"), {})
            income = entry.get("cur", {}).get(currency)
            current_value = Decimal(price["value"]) * quantity
            parts = []
            if income and current_value:
                parts.append((max(0.0, min(1.0, float(income / current_value / Decimal("0.2")))), 0.30))
            amounts = entry.get("amounts", [])
            if len(amounts) >= 2:
                mean = sum(amounts) / len(amounts)
                if mean:
                    variance = sum((amount - mean) ** 2 for amount in amounts) / len(amounts)
                    parts.append((max(0.0, min(1.0, 1 - float(variance.sqrt() / mean))), 0.20))
            average = item.get("average_price")
            if average and Decimal(average["value"]):
                ratio = (Decimal(price["value"]) - Decimal(average["value"])) / Decimal(average["value"])
                parts.append((max(0.0, min(1.0, float((ratio + Decimal("0.5"))))), 0.20))
            prices = series.get(item.get("instrument"), [])
            if len(prices) >= 2:
                mean = sum(prices) / len(prices)
                if mean:
                    variance = sum((value - mean) ** 2 for value in prices) / len(prices)
                    parts.append((max(0.0, min(1.0, 1 - float(variance.sqrt() / mean))), 0.15))
            previous = entry.get("prev", {}).get(currency)
            if income and previous:
                growth = (income - previous) / previous
                parts.append((max(0.0, min(1.0, float((growth + Decimal("0.5"))))), 0.15))
            if not parts:
                continue
            weight = sum(w for _, w in parts)
            score = sum(value * w for value, w in parts) / weight
            ratings[item.get("instrument")] = max(1, min(1000, int(round(score * 1000))))
        return ratings

    @staticmethod
    def _set_yoc(item, yoc):
        entry = yoc.get(item.get("instrument"))
        average = item.get("average_price")
        price = item.get("price")
        quantity = Decimal(item.get("quantity") or 0)
        if not entry or not quantity:
            return
        if average:
            amount = entry.get(average.get("currency", "RUB"))
            cost = Decimal(average["value"]) * quantity
            if cost and amount is not None:
                item["yoc"] = format(amount / cost, "f")
        if price:
            amount = entry.get(price.get("currency", "RUB"))
            cost = Decimal(price["value"]) * quantity
            if cost and amount is not None:
                item["yoc_current"] = format(amount / cost, "f")

    def _attach_metadata(self, conn, portfolio):
        identifiers = {item["instrument"] for item in portfolio["positions"] if item["instrument"]}
        instruments = {}
        if identifiers:
            slots = ", ".join("?" for _ in identifiers)
            instruments = {row["id"]: row for row in conn.execute(
                "SELECT instruments.id, ticker, name, png FROM instruments "
                "LEFT JOIN instrument_logos USING (id) "
                f"WHERE instruments.id IN ({slots})",
                tuple(identifiers),
            )}
        for item in portfolio["positions"]:
            metadata = instruments.get(item["instrument"])
            item["ticker"] = metadata["ticker"] if metadata else ""
            item["name"] = metadata["name"] if metadata else ""
            if metadata and metadata["png"]:
                item["logo"] = b64encode(metadata["png"]).decode("ascii")

    def _aggregate(self, conn, accounts, result, earliest, since):
        result["account"] = {"id": "all", "name": "Все счета"}
        latest = []
        for account in accounts:
            row = conn.execute(
                "SELECT captured, portfolio FROM snapshots WHERE account_id=? ORDER BY slot DESC LIMIT 1",
                (account["id"],),
            ).fetchone()
            if row is not None:
                latest.append(row)
        if not latest:
            return result
        total = Decimal(0)
        categories = {}
        positions = {}
        captured = 0
        yield_weighted = Decimal(0)
        yield_weight = Decimal(0)
        for row in latest:
            portfolio = json.loads(row["portfolio"])
            captured = max(captured, row["captured"])
            value = Decimal(portfolio["total"]["value"])
            total += value
            expected = portfolio.get("expected_yield")
            if expected is not None:
                yield_weighted += Decimal(str(expected)) * value
                yield_weight += value
            for category in portfolio.get("categories", []):
                if category.get("currency") == "RUB":
                    key = category["label"]
                    categories[key] = categories.get(key, Decimal(0)) + Decimal(category["value"])
            for item in portfolio.get("positions", []):
                key = item["instrument"] or item.get("ticker") or item.get("name") or ""
                quantity = Decimal(item.get("quantity") or 0)
                if key not in positions:
                    positions[key] = {
                        "instrument": item["instrument"], "instrument_type": item.get("instrument_type", ""),
                        "kind": item.get("kind", ""), "quantity": str(quantity),
                        "price": item.get("price"), "average_price": item.get("average_price"),
                        "accrued_interest": item.get("accrued_interest"),
                    }
                    continue
                merged = positions[key]
                combined = merged["quantity"] and Decimal(merged["quantity"]) + quantity or quantity
                if item.get("average_price") and merged.get("average_price") and combined:
                    merged["average_price"] = {
                        "value": format(
                            (Decimal(merged["average_price"]["value"]) * Decimal(merged["quantity"])
                             + Decimal(item["average_price"]["value"]) * quantity) / combined, "f"),
                        "currency": merged["average_price"].get("currency", "RUB"),
                    }
                elif item.get("average_price"):
                    merged["average_price"] = item["average_price"]
                merged["quantity"] = str(combined)
        portfolio = {
            "total": {"value": format(total, "f"), "currency": "RUB"},
            "expected_yield": format(yield_weighted / yield_weight, "f") if yield_weight else None,
            "categories": [
                {"label": label, "value": format(value, "f"), "currency": "RUB"}
                for label, value in categories.items()
            ],
            "positions": list(positions.values()),
            "captured": captured,
        }
        self._attach_metadata(conn, portfolio)
        opens = {}
        for account in accounts:
            for key, value in self._open_prices(conn, account["id"], since).items():
                opens.setdefault(key, value)
        for item in portfolio["positions"]:
            if item.get("instrument") in opens and item.get("price"):
                item["open_price"] = {"value": opens[item["instrument"]], "currency": item["price"].get("currency", "RUB")}
        yoc = self._yoc(conn, None, int(time.time()) - 365 * 86_400)
        for item in portfolio["positions"]:
            self._set_yoc(item, yoc)
        ratings = self._ratings(conn, None, portfolio, int(time.time()))
        for item in portfolio["positions"]:
            if item.get("instrument") in ratings:
                item["rating"] = ratings[item["instrument"]]
        slot_data = {}
        for row in conn.execute(
            "SELECT slot, total, account_id FROM snapshots WHERE slot>=? AND captured>=? ORDER BY slot",
            (earliest // INTERVAL, earliest),
        ):
            entry = slot_data.setdefault(row["slot"], {"n": 0, "sum": Decimal(0)})
            entry["n"] += 1
            entry["sum"] += Decimal(row["total"])
        full = max((entry["n"] for entry in slot_data.values()), default=0)
        history = [
            [slot * INTERVAL, format(entry["sum"], "f")]
            for slot, entry in sorted(slot_data.items())
            if entry["n"] == full and entry["sum"] != 0
        ]
        result["portfolio"] = portfolio
        result["history"] = history
        if len(history) > 1:
            result["delta"] = format(Decimal(history[-1][1]) - Decimal(history[0][1]), "f")
        return result

    def weather_city(self, user_id):
        with self.connection(readonly=True) as conn:
            row = conn.execute(
                "SELECT weather_city FROM preferences WHERE user_id=?", (user_id,)
            ).fetchone()
        return row["weather_city"] if row else None

    def set_weather_city(self, user_id, city):
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO preferences (user_id, weather_city) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET weather_city=excluded.weather_city",
                (user_id, city),
            )

    def weather_location(self, user_id):
        with self.connection(readonly=True) as conn:
            row = conn.execute(
                "SELECT weather_city FROM preferences WHERE user_id=?", (user_id,)
            ).fetchone()
        if not row or not row["weather_city"]:
            return None
        try:
            data = json.loads(row["weather_city"])
        except (ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def set_weather_location(self, user_id, location):
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO preferences (user_id, weather_city) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET weather_city=excluded.weather_city",
                (user_id, json.dumps(location, ensure_ascii=False)),
            )

    def save_push(self, endpoint, payload):
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO push_subscriptions (endpoint, payload, updated) VALUES (?, ?, ?) "
                "ON CONFLICT(endpoint) DO UPDATE SET payload=excluded.payload, updated=excluded.updated",
                (endpoint, payload, int(time.time())),
            )

    def push_subscriptions(self):
        with self.connection(readonly=True) as conn:
            return [json.loads(row["payload"]) for row in conn.execute(
                "SELECT payload FROM push_subscriptions"
            )]

    def dashboard(self, account_id, days):
        with self.connection(readonly=True) as conn:
            conn.execute("BEGIN")
            sync = conn.execute("SELECT state, checked FROM sync WHERE id = 1").fetchone()
            accounts = [dict(row) for row in conn.execute(
                "SELECT accounts.id, name, error FROM accounts ORDER BY "
                "EXISTS (SELECT 1 FROM snapshots WHERE account_id=accounts.id) DESC, accounts.id"
            )]
            result = {
                "sync": dict(sync) if sync else {"state": "starting", "checked": None},
                "accounts": accounts, "account": None, "portfolio": None, "history": [], "delta": None,
            }
            earliest = int(time.time()) - days * 86_400
            now = datetime.now(timezone.utc)
            since = int(now.replace(hour=4, minute=0, second=0, microsecond=0).timestamp())
            if account_id == "all":
                return self._aggregate(conn, accounts, result, earliest, since)
            account = next((item for item in accounts if item["id"] == account_id), None)
            if account is None and accounts:
                account = accounts[0]
            result["account"] = account
            if account is None:
                return result
            latest = conn.execute(
                "SELECT captured, portfolio FROM snapshots WHERE account_id=? ORDER BY slot DESC LIMIT 1",
                (account["id"],),
            ).fetchone()
            if latest is None:
                return result
            portfolio = json.loads(latest["portfolio"])
            portfolio["captured"] = latest["captured"]
            self._attach_metadata(conn, portfolio)
            opens = self._open_prices(conn, account["id"], since)
            for item in portfolio["positions"]:
                if item.get("instrument") in opens and item.get("price"):
                    item["open_price"] = {"value": opens[item["instrument"]], "currency": item["price"].get("currency", "RUB")}
            yoc = self._yoc(conn, account["id"], int(time.time()) - 365 * 86_400)
            for item in portfolio["positions"]:
                self._set_yoc(item, yoc)
            ratings = self._ratings(conn, account["id"], portfolio, int(time.time()))
            for item in portfolio["positions"]:
                if item.get("instrument") in ratings:
                    item["rating"] = ratings[item["instrument"]]
            history = [list(row) for row in conn.execute(
                "SELECT captured, total FROM snapshots WHERE account_id=? AND slot>=? AND captured>=? ORDER BY slot",
                (account["id"], earliest // INTERVAL, earliest),
            )]
            result["portfolio"] = portfolio
            result["history"] = history
            if len(history) > 1:
                result["delta"] = format(Decimal(history[-1][1]) - Decimal(history[0][1]), "f")
            return result
