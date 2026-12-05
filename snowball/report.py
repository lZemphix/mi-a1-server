"""Недельный отчёт по портфелю: изменение за 7 дней, топ роста/падения, дивиденды и купоны."""
import html
import json
import time
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal

from analytics import DAY, ZONE

NOTIFY_URL = "http://127.0.0.1:8131/api/send"
TOP = 3
CURRENCY = {"RUB": "₽", "RUR": "₽", "USD": "$", "EUR": "€"}


def next_weekly_run(now):
    target = now.replace(hour=8, minute=0, second=0, microsecond=0)
    candidate = target + timedelta(days=(5 - target.weekday()) % 7)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate


def _money(value, currency):
    amount = abs(Decimal(value))
    body = f"{amount:,.0f}".replace(",", " ")
    sign = "-" if Decimal(value) < 0 else ""
    symbol = CURRENCY.get(currency, currency or "")
    return f"{sign}{body} {symbol}".strip()


def _pct(value):
    return f"{value:+.1f}%"


def build(store, now=None, top=TOP):
    now = int(time.time()) if now is None else now
    week_ago = now - 7 * DAY
    with store.connection(readonly=True) as conn:
        conn.execute("BEGIN")
        accounts = [dict(row) for row in conn.execute("SELECT id FROM accounts ORDER BY id")]
        total_now = Decimal(0)
        total_week = Decimal(0)
        have_now = have_week = False
        now_info = {}
        week_prices = {}
        quantities = {}
        for account in accounts:
            latest = conn.execute(
                "SELECT portfolio FROM snapshots WHERE account_id=? ORDER BY slot DESC LIMIT 1",
                (account["id"],),
            ).fetchone()
            old = conn.execute(
                "SELECT portfolio FROM snapshots WHERE account_id=? AND captured<=? "
                "ORDER BY slot DESC LIMIT 1",
                (account["id"], week_ago),
            ).fetchone()
            if latest and latest["portfolio"]:
                have_now = True
                portfolio = json.loads(latest["portfolio"])
                total_now += Decimal(portfolio["total"]["value"])
                for item in portfolio.get("positions", []):
                    key = item.get("instrument")
                    if not key or not item.get("price"):
                        continue
                    price = Decimal(item["price"]["value"])
                    currency = item["price"].get("currency", "RUB")
                    now_info.setdefault(key, (price, currency))
                    quantities[key] = quantities.get(key, Decimal(0)) + Decimal(item.get("quantity") or 0)
            if old and old["portfolio"]:
                have_week = True
                total_week += Decimal(json.loads(old["portfolio"])["total"]["value"])
                for item in json.loads(old["portfolio"]).get("positions", []):
                    key = item.get("instrument")
                    if key and item.get("price"):
                        week_prices.setdefault(key, Decimal(item["price"]["value"]))

        movers = []
        for key, (price, currency) in now_info.items():
            previous = week_prices.get(key)
            if not previous:
                continue
            change = (price - previous) / previous * 100
            delta = (price - previous) * quantities.get(key, Decimal(0))
            movers.append((key, currency, change, delta))
        gainers = sorted((m for m in movers if m[2] > 0), key=lambda m: m[2], reverse=True)[:top]
        losers = sorted((m for m in movers if m[2] < 0), key=lambda m: m[2])[:top]

        dividends = {}
        coupons = {}
        for row in conn.execute(
            "SELECT instrument, kind, currency, value FROM operations "
            "WHERE occurred>=? AND kind IN ('DIVIDEND','COUPON','DIV_EXT') "
            "AND value IS NOT NULL AND instrument!=''",
            (week_ago,),
        ):
            if not row["currency"]:
                continue
            bucket = coupons if row["kind"] == "COUPON" else dividends
            key = (row["instrument"], row["currency"])
            bucket[key] = bucket.get(key, Decimal(0)) + Decimal(row["value"])

        keys = {m[0] for m in gainers + losers}
        keys |= {key[0] for key in dividends}
        keys |= {key[0] for key in coupons}
        names = {}
        if keys:
            slots = ", ".join("?" for _ in keys)
            for row in conn.execute(
                f"SELECT id, ticker, name FROM instruments WHERE id IN ({slots})", tuple(keys)
            ):
                names[row["id"]] = (row["ticker"], row["name"])

    def label(key):
        ticker, name = names.get(key, ("", ""))
        return ticker or name or key

    if not have_now:
        return None
    start = datetime.fromtimestamp(week_ago, ZONE)
    end = datetime.fromtimestamp(now, ZONE)
    lines = ["📊 <b>Недельный отчёт</b>", f"<code>{start:%d.%m} — {end:%d.%m}</code>"]
    if have_week and total_week:
        diff = total_now - total_week
        lines.append(
            f"Портфель: <b>{_money(total_now, 'RUB')}</b> "
            f"({_money(diff, 'RUB')} / {_pct(diff / total_week * 100)})"
        )
    else:
        lines.append(f"Портфель: <b>{_money(total_now, 'RUB')}</b>")

    if gainers:
        lines.append("\n🚀 <b>Рост:</b>")
        for key, currency, change, delta in gainers:
            lines.append(f"• {html.escape(label(key))} {_pct(change)} ({_money(delta, currency)})")
    if losers:
        lines.append("\n📉 <b>Падение:</b>")
        for key, currency, change, delta in losers:
            lines.append(f"• {html.escape(label(key))} {_pct(change)} ({_money(delta, currency)})")
    if not gainers and not losers:
        lines.append("\n<em>Цены за неделю не изменились</em>" if have_week
                     else "\n<em>Недостаточно истории за неделю</em>")

    if dividends:
        lines.append("\n💸 <b>Дивиденды:</b>")
        for (key, currency), value in sorted(dividends.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"• {html.escape(label(key))}: {_money(value, currency)}")
    if coupons:
        lines.append("\n💵 <b>Купоны:</b>")
        for (key, currency), value in sorted(coupons.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"• {html.escape(label(key))}: {_money(value, currency)}")
    if not dividends and not coupons:
        lines.append("\n💸 Дивиденды/купоны: за неделю не было")

    return "\n".join(lines)


def send(text):
    data = json.dumps({"text": text}).encode("utf-8")
    request = urllib.request.Request(
        NOTIFY_URL, data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except Exception as error:
        return {"ok": False, "error": str(error)}