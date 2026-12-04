import http.client
import json
import re
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal


HOST = "invest-public-api.tbank.ru"
LOGO_HOST = "invest-brands.cdn-tinkoff.ru"
PREFIX = "/rest/tinkoff.public.invest.api.contract.v1."
CATEGORIES = {
    "totalAmountShares": "Акции",
    "totalAmountBonds": "Облигации",
    "totalAmountEtf": "Фонды",
    "totalAmountCurrencies": "Валюты",
    "totalAmountFutures": "Фьючерсы",
    "totalAmountOptions": "Опционы",
    "totalAmountSp": "Структурные ноты",
    "totalAmountDfa": "Цифровые финансовые активы",
}


class BrokerError(Exception):
    def __init__(self, state, status=None):
        super().__init__(state)
        self.state = state
        self.status = status


class LogoUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Account:
    identifier: str
    name: str
    opened: int | None


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing timestamp")
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError("Timestamp has no timezone")
    return int(date.timestamp())


def utc_string(value):
    return datetime.fromtimestamp(value, UTC).isoformat().replace("+00:00", "Z")


def decimal_value(value):
    if not isinstance(value, dict):
        raise ValueError("Invalid money or quotation")
    units = int(value.get("units", 0))
    nano = int(value.get("nano", 0))
    if abs(nano) >= 1_000_000_000:
        raise ValueError("Invalid nanounits")
    return format(Decimal(units) + Decimal(nano).scaleb(-9), "f")


def money(value):
    return {"value": decimal_value(value), "currency": value.get("currency", "").upper()}


def portfolio_snapshot(data):
    raw_positions = data.get("positions", [])
    if not isinstance(raw_positions, list):
        raise ValueError("Invalid positions")
    total = money(data["totalAmountPortfolio"])
    if total["currency"] != "RUB":
        raise ValueError("Unexpected portfolio currency")
    categories = []
    for field, label in CATEGORIES.items():
        if field in data:
            category = money(data[field])
            if category["currency"] == total["currency"] and Decimal(category["value"]):
                categories.append({"label": label, **category})
    positions = []
    for position in raw_positions:
        uid = position.get("instrumentUid")
        figi = position.get("figi")
        positions.append({
            "instrument": uid or figi or "",
            "instrument_type": "UID" if uid else "FIGI",
            "kind": position.get("instrumentType", ""),
            "quantity": decimal_value(position["quantity"]),
            "price": money(position["currentPrice"]) if position.get("currentPrice") else None,
            "average_price": money(position["averagePositionPrice"]) if position.get("averagePositionPrice") else None,
            "accrued_interest": money(position["currentNkd"]) if position.get("currentNkd") else None,
        })
    return {
        "total": total,
        "expected_yield": decimal_value(data["expectedYield"]) if "expectedYield" in data else None,
        "categories": categories,
        "positions": positions,
    }


class TBank:
    def __init__(self, token, ca_path):
        self.token = token
        self.context = ssl.create_default_context(cafile=str(ca_path))

    def _post(self, method, data):
        connection = http.client.HTTPSConnection(HOST, timeout=8, context=self.context)
        try:
            connection.request("POST", PREFIX + method, json.dumps(data), {
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            })
            response = connection.getresponse()
            if response.status != 200:
                state = "authentication_failed" if response.status in (401, 403) else "unavailable"
                raise BrokerError(state, response.status)
            maximum = 4 * 1024 * 1024
            body = response.read(maximum + 1)
            if len(body) > maximum:
                raise BrokerError("invalid_response")
            value = json.loads(body)
            if not isinstance(value, dict):
                raise BrokerError("invalid_response")
            return value
        except ssl.SSLError as error:
            raise BrokerError("tls_error") from error
        except (OSError, http.client.HTTPException) as error:
            raise BrokerError("unavailable") from error
        except ValueError as error:
            raise BrokerError("invalid_response") from error
        finally:
            connection.close()

    def accounts(self):
        data = self._post("UsersService/GetAccounts", {"status": "ACCOUNT_STATUS_OPEN"})
        raw_accounts = data.get("accounts", [])
        if not isinstance(raw_accounts, list):
            raise BrokerError("invalid_response")
        accounts = []
        for account in raw_accounts:
            if not isinstance(account, dict):
                raise BrokerError("invalid_response")
            if account.get("status", "ACCOUNT_STATUS_OPEN") != "ACCOUNT_STATUS_OPEN":
                continue
            level = account.get("accessLevel")
            if level == "ACCOUNT_ACCESS_LEVEL_NO_ACCESS":
                continue
            if level != "ACCOUNT_ACCESS_LEVEL_READ_ONLY":
                raise BrokerError("read_only_required")
            if account.get("id"):
                try:
                    opened = timestamp(account["openedDate"]) if account.get("openedDate") else None
                except ValueError:
                    opened = None
                accounts.append(Account(account["id"], account.get("name") or "Брокерский счёт", opened))
        return accounts

    def portfolio(self, identifier):
        data = self._post("OperationsService/GetPortfolio", {"accountId": identifier, "currency": "RUB"})
        try:
            return portfolio_snapshot(data)
        except (TypeError, KeyError, ValueError, AttributeError) as error:
            raise BrokerError("invalid_response") from error

    def instrument(self, identifier, kind):
        data = self._post("InstrumentsService/GetInstrumentBy", {
            "id": identifier,
            "idType": "INSTRUMENT_ID_TYPE_" + kind,
        })
        item = data.get("instrument") or {}
        brand = item.get("brand") or {}
        return item.get("ticker") or "", item.get("name") or "", brand.get("logoName") or ""

    def operations(self, identifier, start, end):
        request = {
            "accountId": identifier, "from": utc_string(start), "to": utc_string(end),
            "limit": 250, "state": "OPERATION_STATE_EXECUTED",
        }
        rows = []
        seen_pages = set()
        seen_rows = set()
        for _ in range(40):
            page = self._post("OperationsService/GetOperationsByCursor", request)
            try:
                items = page.get("items", [])
                if not isinstance(items, list) or not isinstance(page.get("hasNext", False), bool):
                    raise ValueError
                page_rows = set()
                for item in items:
                    if item.get("brokerAccountId", identifier) != identifier:
                        raise ValueError
                    if item.get("state") not in (None, "OPERATION_STATE_EXECUTED"):
                        continue
                    occurred = timestamp(item.get("date"))
                    if not start <= occurred < end:
                        continue
                    payment = money(item["payment"]) if item.get("payment") else {}
                    kind = item["type"].removeprefix("OPERATION_TYPE_")
                    row = (
                        occurred, kind, item.get("name") or item.get("description") or "",
                        payment.get("value"), payment.get("currency") or "",
                        item.get("instrumentUid") or item.get("figi") or "",
                    )
                    cursor = item.get("cursor")
                    if cursor:
                        marker = (cursor, row)
                        if marker in seen_rows:
                            continue
                        page_rows.add(marker)
                    rows.append(row)
                seen_rows.update(page_rows)
                if not page.get("hasNext"):
                    return rows
                cursor = page["nextCursor"]
                if not isinstance(cursor, str) or not cursor or cursor in seen_pages:
                    raise ValueError
                seen_pages.add(cursor)
                request["cursor"] = cursor
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise BrokerError("invalid_response") from error
        raise BrokerError("range_limit")

    def payouts(self, identifier, kind, start, end):
        dividend = kind in {"share", "etf"}
        method = "GetDividends" if dividend else "GetBondCoupons"
        date_key = "paymentDate" if dividend else "couponDate"
        value_key = "dividendNet" if dividend else "payOneBond"
        record_key = "recordDate" if dividend else "fixDate"
        result = self._post("InstrumentsService/" + method, {
            "instrumentId": identifier, "from": utc_string(start - 90 * 86400 if dividend else start),
            "to": utc_string(end),
        })
        events = []
        try:
            for item in result.get("dividends" if dividend else "events", []):
                if dividend and str(item.get("dividendType", "")).lower() in {"cancelled", "canceled"}:
                    continue
                if not item.get(date_key):
                    continue
                date = timestamp(item[date_key])
                if start <= date < end:
                    events.append({
                        "date": date, "kind": "DIVIDEND" if dividend else "COUPON",
                        "record": timestamp(item[record_key]) if item.get(record_key) else None,
                        "payment": money(item[value_key]) if item.get(value_key) else None,
                    })
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise BrokerError("invalid_response") from error
        return events

    def logo(self, filename):
        if not isinstance(filename, str) or not re.fullmatch(r"[a-z0-9_.-]{1,128}\.png", filename, re.I):
            return None
        path = "/" + filename[:-4] + "x160.png"
        connection = http.client.HTTPSConnection(LOGO_HOST, timeout=4)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            if response.status == 404:
                return None
            if response.status != 200:
                raise LogoUnavailable
            limit = 256 * 1024
            png = response.read(limit + 1)
            if len(png) > limit or not png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
                return None
            width = int.from_bytes(png[16:20], "big")
            height = int.from_bytes(png[20:24], "big")
            if 0 < width <= 640 and 0 < height <= 640:
                return png
            return None
        except (OSError, http.client.HTTPException) as error:
            raise LogoUnavailable from error
        finally:
            connection.close()
