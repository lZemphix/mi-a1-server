import json
import math
import time
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from broker import BrokerError


DAY = 86400
YEAR = 366 * DAY
RECENT = 35 * DAY
PAGE_SIZE = 50
EPOCH = 946684800
ZERO = Decimal(0)
DISPLAY_TIMEZONE = "Asia/Yekaterinburg"
ZONE = ZoneInfo(DISPLAY_TIMEZONE)
CASH_IN = {"INPUT", "INPUT_SWIFT", "INPUT_ACQUIRING", "INP_MULTI"}
CASH_OUT = {"OUTPUT", "OUTPUT_SWIFT", "OUTPUT_ACQUIRING", "OUT_MULTI"}
OUTSIDE_INCOME = {"DIV_EXT"}
SECURITY_TRANSFERS = {"INPUT_SECURITIES", "OUTPUT_SECURITIES", "TRANS_IIS_BS", "TRANS_BS_BS"}
UNVERIFIED_FLOWS = {"BUY_CARD", "SELL_CARD", "DIVIDEND_TRANSFER", "OTHER", "UNSPECIFIED"}
DIVIDENDS = {"DIVIDEND", *OUTSIDE_INCOME}
INCOME_GROUPS = ("dividends", "coupons", "fees", "taxes", "net")
SCHEMA = """
CREATE TABLE IF NOT EXISTS operations (
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    occurred INTEGER NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    value TEXT,
    currency TEXT NOT NULL,
    instrument TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS operations_by_date ON operations (account_id, occurred);
CREATE INDEX IF NOT EXISTS operations_all_dates ON operations (occurred);
CREATE TABLE IF NOT EXISTS operation_sync (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    oldest INTEGER,
    through INTEGER,
    opened INTEGER NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payouts (
    instrument TEXT PRIMARY KEY,
    checked INTEGER,
    attempted INTEGER NOT NULL,
    events TEXT NOT NULL
);
"""


def as_amount(value):
    return format(value, "f")


def as_totals(values):
    return {key: as_amount(value) for key, value in values.items()}


def day_start(now):
    return int(datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def latest_snapshots(conn, account_id=None):
    return conn.execute("""
        SELECT accounts.id, name, error, captured, portfolio
        FROM accounts LEFT JOIN snapshots ON snapshots.account_id=accounts.id
          AND snapshots.slot=(SELECT max(s.slot) FROM snapshots AS s WHERE s.account_id=accounts.id)
        WHERE (? IS NULL OR accounts.id=?)
        ORDER BY accounts.id
    """, (account_id, account_id)).fetchall()


def fetch_operations(broker, identifier, start, end):
    try:
        return broker.operations(identifier, start, end)
    except BrokerError as error:
        if error.state != "range_limit" or end - start <= DAY:
            raise
        middle = (start + end) // 2
        return fetch_operations(broker, identifier, start, middle) + fetch_operations(broker, identifier, middle, end)


class History:
    def __init__(self, store):
        self.store = store

    def account_state(self, account):
        with self.store.connection() as conn:
            row = conn.execute("""
                INSERT INTO accounts (broker_id, name) VALUES (?, ?)
                ON CONFLICT(broker_id) DO UPDATE SET name=excluded.name
                RETURNING id
            """, (account.identifier, account.name)).fetchone()
            account_id = row["id"]
            sync = conn.execute(
                "SELECT oldest, through FROM operation_sync WHERE account_id=?", (account_id,),
            ).fetchone()
            return account_id, *(sync if sync else (None, None))

    def replace(self, account_id, start, end, opened, rows):
        with self.store.connection() as conn:
            conn.execute(
                "DELETE FROM operations WHERE account_id=? AND occurred>=? AND occurred<?",
                (account_id, start, end),
            )
            conn.executemany(
                "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?)",
                ((account_id, *row) for row in rows),
            )
            conn.execute("""
                INSERT INTO operation_sync VALUES (?, ?, ?, ?, 'ready')
                ON CONFLICT(account_id) DO UPDATE SET
                  oldest=min(coalesce(oldest, excluded.oldest), excluded.oldest),
                  through=max(coalesce(through, excluded.through), excluded.through),
                  opened=excluded.opened,
                  state='ready'
            """, (account_id, start, end, opened))

    def failed(self, account_id, opened, state):
        with self.store.connection() as conn:
            conn.execute("""
                INSERT INTO operation_sync VALUES (?, NULL, NULL, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET opened=excluded.opened, state=excluded.state
            """, (account_id, opened, state))

    def sync_account(self, broker, account, now):
        account_id, oldest, through = self.account_state(account)
        opened = min(account.opened if account.opened is not None else EPOCH, now)
        if through is None:
            ranges = [(max(opened, now - YEAR), now)]
        else:
            ranges = []
            if now - through >= 15 * 60:
                start = max(oldest, min(through, now - RECENT))
                ranges.append((start, min(now, start + YEAR)))
            if oldest > opened:
                ranges.append((max(opened, oldest - YEAR), oldest))
        for start, end in ranges:
            if start >= end:
                continue
            try:
                rows = fetch_operations(broker, account.identifier, start, end)
            except BrokerError as error:
                self.failed(account_id, opened, error.state)
                return True
            self.replace(account_id, start, end, opened, rows)
        return oldest is None or oldest > opened or through < now - YEAR

    def sync_payouts(self, broker, now):
        instruments = {}
        with self.store.connection(readonly=True) as conn:
            for row in latest_snapshots(conn):
                if row["portfolio"] is None or row["captured"] < now - 2 * DAY or row["error"]:
                    continue
                for item in json.loads(row["portfolio"])["positions"]:
                    if item["instrument"] and item["kind"] in {"share", "etf", "bond"} and Decimal(item["quantity"]) > 0:
                        instruments[item["instrument"]] = item["kind"]
            checked = {row["instrument"] for row in conn.execute(
                "SELECT instrument FROM payouts WHERE checked>=? OR attempted>=?", (now - DAY, now - 15 * 60),
            )}
        pending = [(key, kind) for key, kind in instruments.items() if key not in checked]
        for key, kind in pending[:12]:
            try:
                events = broker.payouts(key, kind, day_start(now), now + 100 * DAY)
            except BrokerError as error:
                if error.status == 429:
                    return True
                with self.store.connection() as conn:
                    conn.execute("""
                        INSERT INTO payouts VALUES (?, NULL, ?, '[]')
                        ON CONFLICT(instrument) DO UPDATE SET attempted=excluded.attempted
                    """, (key, now))
                continue
            with self.store.connection() as conn:
                conn.execute("""
                    INSERT INTO payouts VALUES (?, ?, ?, ?)
                    ON CONFLICT(instrument) DO UPDATE SET
                        checked=excluded.checked, attempted=excluded.attempted, events=excluded.events
                """, (key, now, now, json.dumps(events)))
        return len(pending) > 12

    def read(self, view, account_id, days, page, now=None):
        now = int(time.time()) if now is None else now
        start = now - days * DAY if days else 0
        with self.store.connection(readonly=True) as conn:
            conn.execute("BEGIN")
            accounts = [dict(row) for row in conn.execute("""
                SELECT accounts.id, accounts.name, oldest, through, opened, state
                FROM accounts LEFT JOIN operation_sync ON operation_sync.account_id=accounts.id
                ORDER BY accounts.id
            """)]
            if account_id is not None and account_id not in {row["id"] for row in accounts}:
                raise ValueError("Unknown account")
            if view == "performance" and account_id is None and accounts:
                account_id = accounts[0]["id"]
            response = {"accounts": accounts, "account": account_id, "timezone": DISPLAY_TIMEZONE}
            if view == "operations":
                response.update(operations(conn, account_id, start, now, page))
            elif view == "income":
                response.update(income(conn, account_id, start, now))
            elif view == "performance":
                state = next((row for row in accounts if row["id"] == account_id), {})
                response.update(performance(conn, account_id, state, start, now))
            elif view == "structure":
                response.update(structure(conn, account_id, now))
            return response


def operations(conn, account_id, start, end, page):
    condition = "operations.occurred>=? AND operations.occurred<=? AND (? IS NULL OR operations.account_id=?)"
    params = (start, end, account_id, account_id)
    count, = conn.execute(f"SELECT count(*) FROM operations WHERE {condition}", params).fetchone()
    items = [dict(row) for row in conn.execute(f"""
        SELECT occurred, kind, title, value, currency, instrument, instruments.ticker,
               instruments.name AS instrument_name, accounts.name AS account_name
        FROM operations JOIN accounts ON accounts.id=operations.account_id
        LEFT JOIN instruments ON instruments.id=operations.instrument
        WHERE {condition}
        ORDER BY occurred DESC, operations.rowid DESC LIMIT ? OFFSET ?
    """, (*params, PAGE_SIZE, (page - 1) * PAGE_SIZE))]
    return {"items": items, "count": count, "page": page, "page_size": PAGE_SIZE}


def income_group(kind):
    if kind in DIVIDENDS:
        return "dividends"
    if kind == "COUPON":
        return "coupons"
    if kind.endswith("_FEE") or kind in {"TRACK_MFEE", "TRACK_PFEE", "OUTPUT_PENALTY"}:
        return "fees"
    if kind.startswith("TAX") or "_TAX" in kind or kind == "OUT_STAMP_DUTY":
        return "taxes"
    return None


def income(conn, account_id, start, now):
    monthly = defaultdict(lambda: dict.fromkeys(INCOME_GROUPS, ZERO))
    totals = defaultdict(lambda: dict.fromkeys(INCOME_GROUPS, ZERO))
    missing = 0
    for row in conn.execute("""
        SELECT occurred, kind, value, currency FROM operations
        WHERE occurred>=? AND occurred<=? AND (? IS NULL OR account_id=?)
    """, (start, now, account_id, account_id)):
        group = income_group(row["kind"])
        if group is None:
            continue
        if not row["currency"] or row["value"] is None:
            missing += 1
            continue
        month = datetime.fromtimestamp(row["occurred"], ZONE).strftime("%Y-%m")
        value = Decimal(row["value"])
        currency = row["currency"]
        for bucket in (monthly[month, currency], totals[currency]):
            bucket[group] += value
            bucket["net"] += value
    portfolio_rows = latest_snapshots(conn, account_id)
    instruments = set()
    for row in portfolio_rows:
        if row["portfolio"] and row["captured"] >= now - 2 * DAY:
            instruments.update(
                item["instrument"] for item in json.loads(row["portfolio"])["positions"]
                if item["instrument"] and item["kind"] in {"share", "etf", "bond"} and Decimal(item["quantity"]) > 0
            )
    upcoming = []
    calendar_checked = set()
    for row in conn.execute("""
        SELECT instrument, events, ticker, name FROM payouts LEFT JOIN instruments ON instruments.id=payouts.instrument
        WHERE checked>=?
    """, (now - 2 * DAY,)):
        if row["instrument"] not in instruments:
            continue
        calendar_checked.add(row["instrument"])
        for event in json.loads(row["events"]):
            if day_start(now) <= event["date"] < now + 90 * DAY:
                upcoming.append({**event, "instrument": row["instrument"], "ticker": row["ticker"], "name": row["name"]})
    quantities = {}
    for row in portfolio_rows:
        if not row["portfolio"]:
            continue
        for item in json.loads(row["portfolio"]).get("positions", []):
            if item.get("instrument"):
                quantities[item["instrument"]] = Decimal(item.get("quantity") or 0)
    for event in upcoming:
        quantity = quantities.get(event["instrument"], 0)
        event["quantity"] = str(quantity)
        payment = event.get("payment")
        event["total"] = as_amount(Decimal(payment["value"]) * quantity) if payment else None
    issuer = defaultdict(lambda: defaultdict(Decimal))
    issuer_count = defaultdict(int)
    for row in conn.execute("""
        SELECT instrument, currency, value FROM operations
        WHERE occurred>=? AND kind IN ('DIVIDEND','COUPON') AND value IS NOT NULL
          AND instrument!='' AND (? IS NULL OR account_id=?)
    """, (now - 365 * DAY, account_id, account_id)):
        if not row["currency"]:
            continue
        issuer[row["instrument"]][row["currency"]] += Decimal(row["value"])
        issuer_count[row["instrument"]] += 1
    names = {}
    if issuer:
        slots = ", ".join("?" for _ in issuer)
        for row in conn.execute(
            f"SELECT id, ticker, name FROM instruments WHERE id IN ({slots})", tuple(issuer)
        ):
            names[row["id"]] = (row["ticker"], row["name"])
    by_issuer = []
    for instrument, currencies in issuer.items():
        ticker, name = names.get(instrument, ("", ""))
        for currency, value in currencies.items():
            by_issuer.append({
                "instrument": instrument, "ticker": ticker, "name": name, "currency": currency,
                "value": as_amount(value), "count": issuer_count[instrument],
            })
    by_issuer.sort(key=lambda item: Decimal(item["value"]), reverse=True)
    forecast = defaultdict(lambda: defaultdict(Decimal))
    forecast_count = defaultdict(int)
    for event in upcoming:
        payment = event.get("payment")
        if not payment:
            continue
        quantity = quantities.get(event["instrument"], 0)
        if not quantity:
            continue
        month = datetime.fromtimestamp(event["date"], ZONE).strftime("%Y-%m")
        forecast[month][payment["currency"]] += Decimal(payment["value"]) * quantity
        forecast_count[month] += 1
    forecast_months = [
        {"month": month, "currency": currency, "total": as_amount(value), "count": forecast_count[month]}
        for month, currencies in sorted(forecast.items())
        for currency, value in currencies.items()
    ]
    return {
        "months": [
            {"month": month, "currency": currency, **as_totals(values)}
            for (month, currency), values in sorted(monthly.items(), reverse=True)
        ],
        "totals": [{"currency": currency, **as_totals(values)} for currency, values in sorted(totals.items())],
        "missing_amounts": missing,
        "upcoming": sorted(upcoming, key=lambda item: (item["date"], item["instrument"])),
        "calendar_pending": len(instruments - calendar_checked),
        "by_issuer": by_issuer[:12],
        "forecast_months": forecast_months,
    }


def xirr(flows):
    daily = defaultdict(Decimal)
    for timestamp, value in flows:
        daily[datetime.fromtimestamp(timestamp, ZONE).date()] += value
    points = [(date, float(value)) for date, value in sorted(daily.items()) if value]
    if len(points) < 2 or any(not math.isfinite(value) for _, value in points):
        return None
    # One sign change guarantees at most one root for the date-ordered flows.
    if sum((left[1] < 0) != (right[1] < 0) for left, right in zip(points, points[1:])) != 1:
        return None
    start = points[0][0]
    terms = [((date - start).days / 365, value) for date, value in points]
    scale = max(abs(value) for _, value in terms)
    terms = [(years, value / scale) for years, value in terms]

    def npv(log_rate):
        shift = max(-log_rate * years for years, _ in terms)
        discounted = [value * math.exp(-log_rate * years - shift) for years, value in terms]
        return math.fsum(discounted) / math.fsum(abs(value) for value in discounted)

    lower, upper = -24.0, 24.0
    low_value = npv(lower)
    if (low_value < 0) == (npv(upper) < 0):
        return None
    for _ in range(85):
        midpoint = (lower + upper) / 2
        value = npv(midpoint)
        if abs(value) < 1e-12:
            return math.expm1(midpoint)
        if (value < 0) == (low_value < 0):
            lower = midpoint
        else:
            upper = midpoint
    return None


def performance(conn, account_id, coverage, requested_start, now):
    if account_id is None:
        return {"state": "no_account"}
    through = coverage.get("through")
    if through is None:
        return {"state": "operations_pending"}
    latest = conn.execute("""
        SELECT captured, total FROM snapshots WHERE account_id=? AND captured<=?
        ORDER BY slot DESC LIMIT 1
    """, (account_id, min(now, through - 1))).fetchone()
    if latest is None:
        return {"state": "snapshots_pending"}
    first = conn.execute("""
        SELECT captured, total FROM snapshots WHERE account_id=? AND captured>=? AND captured<?
        ORDER BY slot LIMIT 1
    """, (account_id, max(requested_start, coverage["oldest"]), latest["captured"])).fetchone()
    if first is None:
        return {"state": "snapshots_pending"}
    start, opening = first["captured"], Decimal(first["total"])
    end, closing = latest["captured"], Decimal(latest["total"])
    result = {
        "from": start, "to": end, "opening": as_amount(opening), "closing": as_amount(closing),
        "state": "ready",
    }
    flows = [(start, -opening), (end, closing)]
    deposits, withdrawals, outside = ZERO, ZERO, ZERO
    for row in conn.execute("""
        SELECT occurred, kind, value, currency FROM operations
        WHERE account_id=? AND occurred>? AND occurred<=?
    """, (account_id, start, end)):
        kind = row["kind"]
        if kind in SECURITY_TRANSFERS:
            return {**result, "state": "security_transfer"}
        if kind in UNVERIFIED_FLOWS:
            return {**result, "state": "unsupported_cash_flow"}
        if kind not in CASH_IN and kind not in CASH_OUT and kind not in OUTSIDE_INCOME:
            continue
        if row["currency"] not in {"RUB", "RUR"} or row["value"] is None:
            return {**result, "state": "unsupported_cash_flow"}
        value = Decimal(row["value"])
        if kind in CASH_IN and value >= 0:
            deposits += value
            flows.append((row["occurred"], -value))
        elif kind in CASH_OUT and value <= 0:
            withdrawals -= value
            flows.append((row["occurred"], -value))
        elif kind in OUTSIDE_INCOME and value >= 0:
            outside += value
            flows.append((row["occurred"], value))
        else:
            return {**result, "state": "unsupported_cash_flow"}
    return {
        **result, "deposits": as_amount(deposits), "withdrawals": as_amount(withdrawals),
        "outside_income": as_amount(outside),
        "profit": as_amount(closing - opening - deposits + withdrawals + outside),
        "xirr": xirr(flows),
    }


def position_value(item):
    price = item.get("price")
    kind = item.get("kind")
    if kind not in {"share", "etf", "bond", "currency"} or not price or price["currency"] not in {"RUB", "RUR"}:
        return None
    unit = Decimal(price["value"])
    if kind == "bond":
        interest = item.get("accrued_interest")
        if not interest:
            return None
        nkd = Decimal(interest["value"])
        if nkd and interest["currency"] not in {"RUB", "RUR"}:
            return None
        unit += nkd
    return unit * Decimal(item["quantity"])


def structure(conn, account_id, now):
    total = ZERO
    categories = defaultdict(Decimal)
    positions = defaultdict(Decimal)
    quantities = defaultdict(Decimal)
    unknown = set()
    contributions = []
    for row in latest_snapshots(conn, account_id):
        value = None
        if row["portfolio"]:
            portfolio = json.loads(row["portfolio"])
            value = Decimal(portfolio["total"]["value"])
            total += value
            for item in portfolio["categories"]:
                categories[item["label"]] += Decimal(item["value"])
            for item in portfolio["positions"]:
                identifier = item["instrument"]
                valued = position_value(item)
                if not identifier or valued is None:
                    unknown.add(identifier or item["kind"] or "unknown")
                    continue
                positions[identifier] += valued
                quantities[identifier] += Decimal(item["quantity"])
        contributions.append({
            "name": row["name"], "captured": row["captured"], "value": as_amount(value) if value is not None else None,
            "stale": row["captured"] is not None and (now - row["captured"] > 30 * 60 or bool(row["error"])),
        })

    def weight(value):
        return float(value / total) if total > 0 else None

    top = []
    ranking = sorted(
        ((key, value) for key, value in positions.items() if value and key not in unknown),
        key=lambda item: abs(item[1]), reverse=True,
    )[:10]
    for key, value in ranking:
        metadata = conn.execute("SELECT ticker, name FROM instruments WHERE id=?", (key,)).fetchone()
        top.append({
            "instrument": key, "ticker": metadata["ticker"] if metadata else "",
            "name": metadata["name"] if metadata else "", "quantity": as_amount(quantities[key]),
            "value": as_amount(value), "weight": weight(value),
        })
    has_values = any(row["value"] is not None for row in contributions)
    remainder = total - sum(categories.values(), ZERO)
    if has_values and remainder:
        categories["Разница с итогом"] = remainder
    return {
        "total": as_amount(total) if has_values else None,
        "sources": contributions, "unvalued": len(unknown), "top": top,
        "categories": [
            {"label": label, "value": as_amount(value), "weight": weight(value)}
            for label, value in sorted(categories.items(), key=lambda item: abs(item[1]), reverse=True)
        ],
    }
