import json
import os
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


DEFAULT_CITY = "Москва"
USER_AGENT = "Snowball/1.0 (+https://192.168.0.122:8443)"
TIMEOUT = 8
CONNECT_TIMEOUT = 5

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO 4677 weather codes -> (Russian description, icon key)
WMO = {
    0: ("Ясно", "sun"),
    1: ("Преимущественно ясно", "sun"),
    2: ("Переменная облачность", "partly"),
    3: ("Пасмурно", "cloud"),
    45: ("Туман", "fog"), 48: ("Туман", "fog"),
    51: ("Морось", "rain"), 53: ("Морось", "rain"), 55: ("Морось", "rain"),
    56: ("Ледяная морось", "rain"), 57: ("Ледяная морось", "rain"),
    61: ("Дождь", "rain"), 63: ("Дождь", "rain"), 65: ("Сильный дождь", "rain"),
    66: ("Ледяной дождь", "rain"), 67: ("Ледяной дождь", "rain"),
    71: ("Снег", "snow"), 73: ("Снег", "snow"), 75: ("Сильный снег", "snow"),
    77: ("Снежные зёрна", "snow"),
    80: ("Ливень", "rain"), 81: ("Ливень", "rain"), 82: ("Сильный ливень", "rain"),
    85: ("Снежный ливень", "snow"), 86: ("Снежный ливень", "snow"),
    95: ("Гроза", "thunder"), 96: ("Гроза с градом", "thunder"), 99: ("Гроза с градом", "thunder"),
}

_SSL = ssl.create_default_context()


def _get(url, timeout=TIMEOUT):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=timeout, context=_SSL) as response:
        return json.loads(response.read().decode("utf-8"))


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def forex():
    data = _get("https://www.cbr-xml-daily.ru/daily_json.js")
    valute = data.get("Valute", {})
    usd = valute.get("USD", {})
    eur = valute.get("EUR", {})
    return {
        "source": "ЦБ РФ",
        "date": data.get("Date"),
        "usd": _number(usd.get("Value")),
        "eur": _number(eur.get("Value")),
    }


def crypto():
    pairs = (("BTC", "BTCUSDT"), ("SOL", "SOLUSDT"), ("GRAM", "GRAMUSDT"))
    result = []
    for label, symbol in pairs:
        try:
            data = _get(f"https://api.binance.com/api/v3/ticker/price?symbol={symbol}", timeout=6)
            price = _number(data.get("price"))
        except (HTTPError, URLError, OSError, ValueError):
            price = None
        result.append({"symbol": label, "pair": f"{label}/USDT", "price": price})
    return result


def _wmo(code):
    return WMO.get(code, ("", "cloud"))


def _geocode(city):
    data = _get(f"{GEO_URL}?name={quote(city)}&count=1&language=ru&format=json")
    results = data.get("results") or []
    if not results:
        raise ValueError("city not found")
    place = results[0]
    label = ", ".join(
        part for part in (place.get("name"), place.get("admin1"), place.get("country")) if part
    )
    return place["latitude"], place["longitude"], label or city


def search(query):
    data = _get(f"{GEO_URL}?name={quote(query)}&count=8&language=ru&format=json")
    results = []
    for place in data.get("results") or []:
        label = ", ".join(
            part for part in (place.get("name"), place.get("admin1"), place.get("country")) if part
        )
        results.append({
            "name": place.get("name"),
            "label": label or place.get("name"),
            "lat": place.get("latitude"),
            "lon": place.get("longitude"),
        })
    return results


def reverse(latitude, longitude):
    try:
        data = _get(
            "https://nominatim.openstreetmap.org/reverse"
            f"?lat={latitude}&lon={longitude}&format=json&accept-language=ru",
            timeout=6,
        )
    except (HTTPError, URLError, OSError, ValueError):
        return None
    address = data.get("address") or {}
    name = (
        address.get("city") or address.get("town") or address.get("village")
        or address.get("state") or (data.get("display_name") or "").split(",")[0]
    )
    return (name or "").strip() or None


def tile(z, x, y):
    request = Request(
        f"https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        headers={"User-Agent": USER_AGENT, "Accept": "image/png"},
    )
    with urlopen(request, timeout=TIMEOUT, context=_SSL) as response:
        return response.read(), response.headers.get("Content-Type", "image/png")


def _forecast(latitude, longitude, label):
    data = _get(
        f"{FORECAST_URL}?latitude={latitude}&longitude={longitude}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset"
        "&timezone=auto&forecast_days=7"
    )
    current = data.get("current") or {}
    code = current.get("weather_code")
    desc = _wmo(code)[0]
    daily = data.get("daily") or {}
    times = daily.get("time") or []
    maxima = daily.get("temperature_2m_max") or []
    minima = daily.get("temperature_2m_min") or []
    codes = daily.get("weather_code") or []
    sunrises = daily.get("sunrise") or []
    sunsets = daily.get("sunset") or []
    days = []
    for index, day in enumerate(times):
        day_code = codes[index] if index < len(codes) else None
        days.append({
            "date": day,
            "maxtemp": _number(maxima[index]) if index < len(maxima) else None,
            "mintemp": _number(minima[index]) if index < len(minima) else None,
            "code": day_code,
            "summary": _wmo(day_code)[0],
            "sunrise": sunrises[index] if index < len(sunrises) else None,
            "sunset": sunsets[index] if index < len(sunsets) else None,
        })
    return {
        "city": label,
        "temp": _number(current.get("temperature_2m")),
        "feels": _number(current.get("apparent_temperature")),
        "humidity": _number(current.get("relative_humidity_2m")),
        "wind": _number(current.get("wind_speed_10m")),
        "desc": desc,
        "code": code,
        "observation": current.get("time"),
        "days": days,
    }


def weather(city):
    city = (city or "").strip() or DEFAULT_CITY
    latitude, longitude, label = _geocode(city)
    return _forecast(latitude, longitude, label)


def weather_point(latitude, longitude, label=None):
    label = (label or "").strip() or reverse(latitude, longitude) or f"{latitude:.3f}, {longitude:.3f}"
    return _forecast(latitude, longitude, label)


def market():
    try:
        rates = forex()
    except (HTTPError, URLError, OSError, ValueError):
        rates = {"source": "ЦБ РФ", "date": None, "usd": None, "eur": None}
    return {"forex": rates, "crypto": crypto(), "updated": int(time.time())}