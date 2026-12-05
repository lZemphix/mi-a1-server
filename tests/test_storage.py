import json

import storage


def RUB(v):
    return {"value": str(v), "currency": "RUB"}


def make_store(tmp_path):
    return storage.Store(tmp_path / "p.sqlite3")


def test_weather_location_roundtrip(tmp_path):
    store = make_store(tmp_path)
    assert store.weather_location("u1") is None
    store.set_weather_location("u1", {"lat": 55.7, "lon": 49.1, "label": "Казань"})
    assert store.weather_location("u1") == {"lat": 55.7, "lon": 49.1, "label": "Казань"}


def test_aggregate_expected_yield_weighted(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": -10.0,
        "categories": [], "positions": [],
    })
    store.account_result("a2", "B", now, portfolio={
        "total": {"value": "3000", "currency": "RUB"}, "expected_yield": 20.0,
        "categories": [], "positions": [],
    })
    data = store.dashboard("all", 30)
    # weighted: (1000*-10 + 3000*20) / 4000 = 12.5
    assert abs(float(data["portfolio"]["expected_yield"]) - 12.5) < 1e-6
    assert data["account"]["id"] == "all"


def test_aggregate_expected_yield_none_when_missing(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": None,
        "categories": [], "positions": [],
    })
    data = store.dashboard("all", 30)
    assert data["portfolio"]["expected_yield"] is None


def test_yoc(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": 0,
        "categories": [],
        "positions": [{"instrument": "inv1", "kind": "share", "quantity": "10",
                       "price": RUB(100), "average_price": RUB(80)}],
    })
    with store.connection() as conn:
        conn.execute(
            "INSERT INTO operations (account_id, occurred, kind, title, value, currency, instrument) "
            "VALUES ((SELECT id FROM accounts WHERE broker_id='a1'), ?, 'DIVIDEND', 'Див', '40', 'RUB', 'inv1')",
            (now - 100 * 86_400,),
        )
    data = store.dashboard("all", 30)
    pos = data["portfolio"]["positions"][0]
    # income 40 / cost (80*10=800) = 0.05
    assert abs(float(pos["yoc"]) - 0.05) < 1e-9


def test_aggregate_excludes_partial_slots(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000
    slot = now // storage.INTERVAL
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": 0, "categories": [], "positions": []})
    store.account_result("a2", "B", now, portfolio={
        "total": {"value": "2000", "currency": "RUB"}, "expected_yield": 0, "categories": [], "positions": []})
    # partial slot: only a1 reported (a2 missing) -> must be excluded
    with store.connection() as conn:
        conn.execute(
            "INSERT INTO snapshots VALUES ((SELECT id FROM accounts WHERE broker_id='a1'), ?, ?, '1000', '{}')",
            (slot - 1, (slot - 1) * storage.INTERVAL),
        )
    data = store.dashboard("all", 30)
    values = [float(v) for _, v in data["history"]]
    assert all(v > 500 for v in values)


def test_rating_attached(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000
    store.account_result("a1", "A", now, portfolio={
        "total": {"value": "1000", "currency": "RUB"}, "expected_yield": 0, "categories": [],
        "positions": [{"instrument": "inv1", "kind": "share", "quantity": "10",
                       "price": RUB(100), "average_price": RUB(80)}],
    })
    with store.connection() as conn:
        conn.execute("INSERT INTO instruments VALUES ('inv1','SBER','Сбербанк')")
        conn.execute(
            "INSERT INTO operations (account_id,occurred,kind,title,value,currency,instrument) "
            "VALUES ((SELECT id FROM accounts WHERE broker_id='a1'),?,'DIVIDEND','Див','40','RUB','inv1')",
            (now - 100 * 86_400,),
        )
    data = store.dashboard("all", 30)
    position = data["portfolio"]["positions"][0]
    assert "rating" in position
    assert 1 <= position["rating"] <= 1000