import market


def test_number():
    assert market._number("12.5") == 12.5
    assert market._number(3) == 3.0
    assert market._number("x") is None
    assert market._number(None) is None


def test_wmo_mapping():
    assert market._wmo(0) == ("Ясно", "sun")
    assert market._wmo(2)[1] == "partly"
    assert market._wmo(3)[1] == "cloud"
    assert market._wmo(45)[1] == "fog"
    assert market._wmo(61)[1] == "rain"
    assert market._wmo(71)[1] == "snow"
    assert market._wmo(95)[1] == "thunder"
    assert market._wmo(999)[1] == "cloud"


def test_forex(monkeypatch):
    def fake_get(url, timeout=0):
        return {"Valute": {"USD": {"Value": 82.5}, "EUR": {"Value": 89.9}}, "Date": "2026-12-04"}

    monkeypatch.setattr(market, "_get", fake_get)
    data = market.forex()
    assert data["usd"] == 82.5
    assert data["eur"] == 89.9
    assert data["source"] == "ЦБ РФ"


def test_crypto(monkeypatch):
    def fake_get(url, timeout=0):
        return {"price": "53266.26"}

    monkeypatch.setattr(market, "_get", fake_get)
    data = market.crypto()
    assert len(data) == 3
    assert data[0]["pair"] == "BTC/USDT"
    assert data[0]["price"] == 53266.26
    assert data[2]["pair"] == "GRAM/USDT"


def test_search(monkeypatch):
    def fake_get(url, timeout=0):
        return {"results": [
            {"name": "Казань", "admin1": "Татарстан", "country": "Россия", "latitude": 55.7, "longitude": 49.1},
        ]}

    monkeypatch.setattr(market, "_get", fake_get)
    data = market.search("Казань")
    assert data[0]["lat"] == 55.7
    assert "Казань" in data[0]["label"]


def test_weather_point(monkeypatch):
    def fake_get(url, timeout=0):
        if "forecast" in url:
            return {
                "current": {"temperature_2m": -6.1, "apparent_temperature": -10.5,
                            "relative_humidity_2m": 89, "weather_code": 71, "wind_speed_10m": 9},
                "daily": {"time": ["2026-12-04"], "temperature_2m_max": [-5], "temperature_2m_min": [-8],
                          "weather_code": [71], "sunrise": ["08:39"], "sunset": ["15:59"]},
            }
        return {}

    monkeypatch.setattr(market, "_get", fake_get)
    data = market.weather_point(55.7, 49.1, "Казань")
    assert data["city"] == "Казань"
    assert data["temp"] == -6.1
    assert data["code"] == 71
    assert len(data["days"]) == 1
    assert data["days"][0]["maxtemp"] == -5


def test_market_shape(monkeypatch):
    monkeypatch.setattr(market, "forex", lambda: {"usd": 1, "eur": 2, "date": None, "source": "x"})
    monkeypatch.setattr(market, "crypto", lambda: [])
    data = market.market()
    assert "forex" in data and "crypto" in data and "updated" in data