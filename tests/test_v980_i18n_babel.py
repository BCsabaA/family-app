"""Integration tests for v9.8.0 Flask-Babel i18n (en default + hu user preference, global UI & weather localization)."""
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User
from app.services import weather_service


def _mock_weather_fetch(url: str, timeout: int = 8, retries: int = 3) -> dict:
    if "https://api.open-meteo.com" in url:
        today = date.today()
        days_iso = [(today + timedelta(days=i)).isoformat() for i in range(14)]
        return {
            "current": {
                "temperature_2m": 11.2,
                "apparent_temperature": 9.8,
                "relative_humidity_2m": 65,
                "precipitation": 0.0,
                "weather_code": 2,
                "wind_speed_10m": 13.0,
                "is_day": 1,
            },
            "daily": {
                "time": days_iso,
                "weather_code": [2] * 14,
                "temperature_2m_max": [14.0] * 14,
                "temperature_2m_min": [4.0] * 14,
                "precipitation_sum": [0.0] * 14,
                "precipitation_probability_max": [10] * 14,
                "wind_speed_10m_max": [15.0] * 14,
                "sunrise": [f"{d}T06:55" for d in days_iso],
                "sunset": [f"{d}T16:10" for d in days_iso],
                "uv_index_max": [2.0] * 14,
            },
            "hourly": {
                "temperature_2m": [10.0] * (14 * 24),
                "precipitation": [0.0] * (14 * 24),
                "wind_speed_10m": [12.0] * (14 * 24),
                "weather_code": [2] * (14 * 24),
            },
        }
    if "archive-api.open-meteo.com" in url:
        return {
            "hourly": {
                "temperature_2m": [6.0] * (16 * 24),
                "precipitation": [0.0] * (16 * 24),
                "wind_speed_10m": [14.0] * (16 * 24),
            }
        }
    raise AssertionError(f"Unexpected URL: {url}")


def test_v980_babel_en_default_hu_switch_and_localized_weather_cache(client, app, monkeypatch):
    """Verify default EN UI, switching to HU in /settings, invalid locale fallback, and multilingual WeatherCache reads."""
    ensure_default_apps()
    ensure_currencies_and_countries()
    monkeypatch.setattr(weather_service, "_fetch_json", _mock_weather_fetch)

    user = User(username="v980_user", display_name="Csabi", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    assert user.language == "en"
    client.post("/login", data={"username": "v980_user", "password": "pass123"})

    # 1. Default English UI (html lang="en", English Start Menu & Settings & Weather API)
    settings_en = client.get("/settings")
    assert settings_en.status_code == 200
    en_html = settings_en.data.decode("utf-8")
    assert '<html lang="en"' in en_html
    assert "Interface Language" in en_html
    assert "Sign Out" in en_html
    assert "Weather Forecast (30 Days)" in en_html

    # Warm up WeatherCache in English
    fc_en = client.get("/weather/api/forecast")
    assert fc_en.status_code == 200
    en_data = fc_en.get_json()
    assert en_data["current"]["condition_label"] == "Partly cloudy"
    assert en_data["days"][0]["source_label"] == "Numerical forecast"
    assert "year average" in en_data["days"][14]["source_label"]

    # 2. Switch user preference to Hungarian ("hu")
    save_hu = client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    assert save_hu.status_code == 200
    db.session.refresh(user)
    assert user.language == "hu"

    hu_html = save_hu.data.decode("utf-8")
    assert '<html lang="hu"' in hu_html
    assert "Felület nyelve" in hu_html
    assert "Kijelentkezés" in hu_html
    assert "Időjárás előrejelzés (30 nap)" in hu_html

    # 3. Same cached WeatherCache entry is served localized in Hungarian!
    fc_hu = client.get("/weather/api/forecast")
    assert fc_hu.status_code == 200
    hu_data = fc_hu.get_json()
    assert hu_data["current"]["condition_label"] == "Részben felhős"
    assert hu_data["days"][0]["source_label"] == "Numerikus előrejelzés"
    assert "éves átlag" in hu_data["days"][14]["source_label"]

    # 4. Unsupported language code is ignored safely (stays on current valid language)
    client.post("/settings", data={"language": "xx"}, follow_redirects=True)
    db.session.refresh(user)
    assert user.language == "hu"
