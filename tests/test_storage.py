import json

import storage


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