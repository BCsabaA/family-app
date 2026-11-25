"""Integration tests for v9.7.0 Family Weather: User city preference, taskbar button, DB cache, 28-day forecast + 5-year climatology, and search history."""
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User
from app.models.weather import WeatherCache, WeatherSearchHistory
from app.services import weather_service


def _make_mock_fetch():
    """Return a deterministic offline mock for Open-Meteo geocode, forecast, and archive APIs."""
    calls = {"geocode": 0, "forecast": 0, "archive": 0}

    def fake_fetch(url: str, timeout: int = 8) -> dict:
        if "geocoding-api.open-meteo.com" in url:
            calls["geocode"] += 1
            return {
                "results": [
                    {
                        "name": "Szeged",
                        "admin1": "Csongrád-Csanád",
                        "country": "Magyarország",
                        "latitude": 46.2530,
                        "longitude": 20.1414,
                    }
                ]
            }

        if "https://api.open-meteo.com" in url:
            calls["forecast"] += 1
            today = date.today()
            days_iso = [(today + timedelta(days=i)).isoformat() for i in range(14)]
            return {
                "current": {
                    "temperature_2m": 12.4,
                    "apparent_temperature": 10.8,
                    "relative_humidity_2m": 68,
                    "precipitation": 0.2,
                    "weather_code": 2,
                    "wind_speed_10m": 14.5,
                    "is_day": 1,
                },
                "daily": {
                    "time": days_iso,
                    "weather_code": [2] * 14,
                    "temperature_2m_max": [15.0 + (i % 3) for i in range(14)],
                    "temperature_2m_min": [5.0 + (i % 2) for i in range(14)],
                    "precipitation_sum": [1.2 if i % 4 == 0 else 0.0 for i in range(14)],
                    "precipitation_probability_max": [60 if i % 4 == 0 else 10 for i in range(14)],
                    "wind_speed_10m_max": [18.0] * 14,
                    "sunrise": [f"{d}T06:55" for d in days_iso],
                    "sunset": [f"{d}T16:10" for d in days_iso],
                    "uv_index_max": [2.5] * 14,
                },
                "hourly": {
                    "temperature_2m": [10.0 + (h % 6) for h in range(14 * 24)],
                    "precipitation": [0.1 if h % 12 == 0 else 0.0 for h in range(14 * 24)],
                    "wind_speed_10m": [12.0 + (h % 5) for h in range(14 * 24)],
                    "weather_code": [2] * (14 * 24),
                },
            }

        if "archive-api.open-meteo.com" in url:
            calls["archive"] += 1
            return {
                "hourly": {
                    "temperature_2m": [6.0 + (h % 4) for h in range(14 * 24)],
                    "precipitation": [0.2 if (h % 24 == 10) else 0.0 for h in range(14 * 24)],
                    "wind_speed_10m": [15.0] * (14 * 24),
                }
            }

        raise AssertionError(f"Unexpected URL called in test: {url}")

    return fake_fetch, calls


def test_v970_weather_settings_taskbar_28day_forecast_cache_and_history(client, app, monkeypatch):
    """Verify weather city preference, taskbar button rendering, 28-day forecast (14+14), DB caching, and search history CRUD."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    mock_fetch, calls = _make_mock_fetch()
    monkeypatch.setattr(weather_service, "_fetch_json", mock_fetch)

    admin = User(username="v970_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v970_admin", "password": "pass123"})

    # 1. Save user's home weather city & coordinates in /settings
    pref_resp = client.post(
        "/settings",
        data={
            "weather_city": "Győr",
            "weather_lat": "47.6875",
            "weather_lon": "17.6504",
        },
        follow_redirects=True,
    )
    assert pref_resp.status_code == 200
    db.session.refresh(admin)
    assert admin.weather_city == "Győr"
    assert round(admin.weather_lat, 4) == 47.6875

    # 2. Taskbar button & Weather Modal render on Desktop next to the Clock
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    html = desk_resp.data.decode("utf-8")
    assert 'id="taskbarWeatherBtn"' in html
    assert 'id="weatherForecastModal"' in html
    assert "Győr" in html
    assert html.index('id="taskbarWeatherBtn"') < html.index('id="taskbarClock"')

    # 3. /weather/api/current fetches once and serves subsequent call from DB cache
    cur1 = client.get("/weather/api/current")
    assert cur1.status_code == 200
    c1_json = cur1.get_json()
    assert c1_json["status"] == "ok"
    assert c1_json["current"]["city"] == "Győr"
    assert c1_json["current"]["temperature"] == 12.4
    assert c1_json["current"]["icon_class"] == "bi-cloud-sun-fill"
    assert calls["forecast"] == 1

    cur2 = client.get("/weather/api/current")
    assert cur2.status_code == 200
    assert calls["forecast"] == 1  # Served from WeatherCache!

    # 4. /weather/api/geocode returns matching cities
    geo_resp = client.get("/weather/api/geocode?q=Szeged")
    assert geo_resp.status_code == 200
    geo_json = geo_resp.get_json()
    assert geo_json["results"][0]["city"] == "Szeged"
    assert calls["geocode"] == 1

    # 5. /weather/api/forecast for searched city returns 28 days (14 forecast + 14 statistical) and saves search history
    fc_resp = client.get(
        "/weather/api/forecast?lat=46.253&lon=20.1414&city=Szeged&country=Magyarorsz%C3%A1g&admin1=Csongr%C3%A1d-Csan%C3%A1d&save_history=1"
    )
    assert fc_resp.status_code == 200
    fc_json = fc_resp.get_json()
    assert fc_json["status"] == "ok"
    assert fc_json["forecast_count"] == 14
    assert fc_json["statistical_count"] == 14
    assert len(fc_json["days"]) == 28
    assert fc_json["days"][0]["source"] == "forecast"
    assert fc_json["days"][14]["source"] == "statistical"
    assert len(fc_json["days"][0]["hourly"]["hours"]) == 24
    assert len(fc_json["days"][14]["hourly"]["temp"]) == 24
    assert calls["archive"] == 5  # 5 historical years fetched once

    # Repeat forecast call should hit WeatherCache without new API calls
    fc_cached = client.get("/weather/api/forecast?lat=46.253&lon=20.1414&city=Szeged")
    assert fc_cached.status_code == 200
    assert calls["archive"] == 5
    assert db.session.scalar(db.select(db.func.count(WeatherCache.cache_key))) >= 3

    # 6. Search history contains Szeged and supports deletion
    hist_rows = db.session.scalars(db.select(WeatherSearchHistory).filter_by(user_id=admin.id)).all()
    assert len(hist_rows) == 1
    assert hist_rows[0].city_name == "Szeged"

    del_resp = client.post(f"/weather/api/history/{hist_rows[0].id}/delete")
    assert del_resp.status_code == 200
    assert del_resp.get_json()["history"] == []
