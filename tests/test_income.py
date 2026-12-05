import json

import storage
from analytics import income


def test_income_by_issuer_and_forecast(tmp_path):
    store = storage.Store(tmp_path / "p.sqlite3")
    now = 1_800_000_000
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": 0, "categories": [],
        "positions": [{"instrument": "inv1", "kind": "share", "quantity": "10",
                       "price": {"value": "100", "currency": "RUB"}}],
    })
    with store.connection() as conn:
        conn.execute("INSERT INTO instruments VALUES ('inv1','SBER','Сбербанк')")
        conn.execute(
            "INSERT INTO operations (account_id,occurred,kind,title,value,currency,instrument) "
            "VALUES ((SELECT id FROM accounts WHERE broker_id='a1'),?,'DIVIDEND','Див','40','RUB','inv1')",
            (now - 100 * 86_400,),
        )
        conn.execute(
            "INSERT INTO payouts (instrument,checked,attempted,events) VALUES ('inv1',?,0,?)",
            (now, json.dumps([{"date": now + 10 * 86_400, "payment": {"value": "5", "currency": "RUB"}}])),
        )
    with store.connection(readonly=True) as conn:
        data = income(conn, None, now - 90 * 86_400, now)
    assert any(x["instrument"] == "inv1" and float(x["value"]) == 40 for x in data["by_issuer"])
    assert data["forecast_months"]
    assert float(data["forecast_months"][0]["total"]) == 50
    event = data["upcoming"][0]
    assert float(event["quantity"]) == 10
    assert float(event["total"]) == 50